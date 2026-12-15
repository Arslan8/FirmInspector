"""Find possible incoming entries to sized Thumb functions and unsized assembly fragments."""
from bisect import bisect_right
from collections import defaultdict

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone import arm as A

from ..common.thumb import is_single_pop_pc
from .literals import direct_services_kernel, read_linked_data


_BRANCHES = {A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ}
_MASK = 0xffffffff
_CALLS = {A.ARM_INS_BL, A.ARM_INS_BLX}


def _falls_through(ins):
    if ins.cc not in (A.ARM_CC_INVALID, A.ARM_CC_AL) or ins.id in (A.ARM_INS_BL, A.ARM_INS_BLX):
        return True
    if ins.id in (A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
        return True
    return (ins.id not in (A.ARM_INS_B, A.ARM_INS_BX, A.ARM_INS_TBB, A.ARM_INS_TBH)
            and not is_single_pop_pc(ins) and A.ARM_REG_PC not in ins.regs_access()[1])


def _uncovered(image, covered, mappings, points, canonical=False):
    """(possible unsized instruction starts, halfwords inside unsized instructions), each mapped to its decoding limit.

    With ``canonical``, a run of unsized code in a ``$t`` region is decoded
    at actual widths from the mark or from the end of the sized instruction
    before it, as the assembler laid it out. The second halfword of each
    four-byte instruction there is not an instruction start of that code:
    like a halfword inside a sized instruction, it is returned apart, and
    only a reference that may name the inside of an instruction enters it.
    Where a run does not decode, every later halfword of the region stays
    possible.
    """
    limits, within = {}, {}
    decoder = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB) if canonical else None
    marks = sorted(mappings)
    for section in image.elf.iter_sections():
        if section["sh_flags"] & 6 != 6 or section["sh_type"] != "SHT_PROGBITS":
            continue
        base, size = section["sh_addr"], section["sh_size"]
        end = base + size
        if not any(p["p_flags"] & 1 and p["p_vaddr"] <= base and end <= p["p_vaddr"] + p["p_filesz"]
                   for p in image.loads):
            continue
        if base not in covered:
            points.add(base)
        bounds = [base, *marks[bisect_right(marks, base):bisect_right(marks, end - 1)], end]
        for lo, hi in zip(bounds, bounds[1:]):
            mode = mappings.get(lo, set())
            if mode == {"$d"}:
                continue
            if "$t" in mode and lo not in covered:
                points.add(lo)
            for pc in range(lo, hi - 1, 2):
                if pc not in covered:
                    limits[pc] = hi
                    if mode != {"$t"}:
                        points.add(pc)  # Missing or ambiguous code mapping.
            pc = lo
            while canonical and mode == {"$t"} and pc < hi - 1:
                if pc in covered:
                    pc += 2
                    continue
                ins = next(decoder.disasm(image.read(pc, min(4, hi - pc)), pc, count=1), None)
                if ins is None:
                    break
                if ins.size == 4 and pc + 2 in limits:
                    within[pc + 2] = hi
                pc += ins.size
    for pc in within:
        del limits[pc]
    return limits, within


def _register_target(ins):
    if ins.id in (A.ARM_INS_BX, A.ARM_INS_BLX) and ins.operands[0].type == A.ARM_OP_REG:
        reg = ins.operands[0].reg
        if ins.id != A.ARM_INS_BX or reg != A.ARM_REG_LR:
            return reg
    if (ins.id == A.ARM_INS_MOV and len(ins.operands) == 2
            and ins.operands[0].reg == A.ARM_REG_PC and ins.operands[1].type == A.ARM_OP_REG
            and ins.operands[1].reg != A.ARM_REG_LR):
        return ins.operands[1].reg
    return None


def _indirect_destination(body, pc, roots, direct_targets, literals, readonly_word, refined=False):
    """Prove the destination from the final straight-line sequence before the transfer.

    ``refined`` applies catalog train 2's transfer (``caller_facts._step``).
    """
    from .caller_facts import _step

    sequence = []
    cursor = pc
    while cursor not in roots and cursor not in direct_targets:
        prev = body.get(cursor - 2) or body.get(cursor - 4)
        if (prev is None or prev.address + prev.size != cursor or prev.cc not in
                (A.ARM_CC_AL, A.ARM_CC_INVALID) or prev.id == A.ARM_INS_IT or
                prev.id in _BRANCHES or prev.id in (A.ARM_INS_BL, A.ARM_INS_BLX) or
                not _falls_through(prev)):
            break
        sequence.append(prev)
        cursor = prev.address
    regs, stack = {}, {}
    for prev in reversed(sequence):
        _step(prev, regs, stack, literals, readonly_word, refined)
    return regs.get(_register_target(body[pc]))


_PC_LOADS = frozenset((A.ARM_INS_LDM, A.ARM_INS_LDMDB, A.ARM_INS_POP, A.ARM_INS_LDR, A.ARM_INS_LDRD))
_TRANSFERS = frozenset((A.ARM_INS_B, A.ARM_INS_BL, A.ARM_INS_BLX, A.ARM_INS_BX, A.ARM_INS_CBZ, A.ARM_INS_CBNZ,
                        A.ARM_INS_TBB, A.ARM_INS_TBH))


def _arithmetic_pc_write(ins):
    """Whether ``ins`` writes PC with a computed value: no load, branch or register move."""
    return (A.ARM_REG_PC in ins.regs_access()[1] and ins.id not in _PC_LOADS and ins.id not in _TRANSFERS
            and _register_target(ins) is None and not any(op.type == A.ARM_OP_MEM for op in ins.operands))


def _fragment_destination(decoded, pc, landings, literals, readonly_word, predicated):
    """Prove an unsized register transfer's destination from its straight-line predecessors, or None.

    ``decoded`` holds the unsized instructions reached so far. The walk
    stops at a landing (an entry or a branch target), at a merge of two
    decoded fall-throughs, at a call, and at an instruction a skipped IT arm
    could leave unexecuted; the words before that are unknown. A conditional
    branch whose fall-through continues the line changes no register.
    """
    from .caller_facts import _step

    sequence, cursor = [], pc
    while cursor not in landings:
        before = [ins for ins in (decoded.get(cursor - 2), decoded.get(cursor - 4))
                  if ins is not None and ins.address + ins.size == cursor]
        if len(before) != 1:
            break
        prev = before[0]
        if prev.id in _BRANCHES and _falls_through(prev):
            cursor = prev.address
            continue
        if (_conditional(prev, predicated) or prev.id == A.ARM_INS_IT or prev.id in _BRANCHES
                or prev.id in _CALLS or not _falls_through(prev)):
            break
        sequence.append(prev)
        cursor = prev.address
    regs, stack = {}, {}
    for prev in reversed(sequence):
        _step(prev, regs, stack, literals, readonly_word, True)
    return regs.get(_register_target(decoded[pc]))


def _combined_code(functions, decoded, branches):
    """(instructions, branch and merge predecessors, unique fall-through predecessor) of sized and unsized code.

    Two instructions that fall through to one address (overlapping unsized
    decodings) are both listed as predecessors of it.
    """
    body = {}
    for _, _, insns in functions:
        for pc, ins in insns.items():
            body.setdefault(pc, ins)
    for pc, ins in decoded.items():
        body.setdefault(pc, ins)
    preds = defaultdict(set)
    for target, sources in branches.items():
        preds[target].update(sources)
    for pc, ins in decoded.items():
        if ins.id in _BRANCHES:
            preds[ins.operands[-1].imm & _MASK].add(pc)
    falls = defaultdict(list)
    for ins in body.values():
        if _falls_through(ins):
            falls[ins.address + ins.size].append(ins)
    ends = {}
    for end, items in falls.items():
        if len(items) == 1:
            ends[end] = items[0]
        else:
            preds[end].update(ins.address for ins in items)
    return body, preds, ends


def _absolute_table(image, ins, before, landings, in_it, mappings, starts):
    """Resolve CMP/BHI/ADR/LDR PC,[base,index,LSL #2] from read-only data."""
    adr = before.get(ins.address)
    guard = before.get(adr.address) if adr is not None else None
    cmp = before.get(guard.address) if guard is not None else None
    if (cmp is None or cmp.id != A.ARM_INS_CMP or guard.id != A.ARM_INS_B or guard.cc != A.ARM_CC_HI
            or adr.id != A.ARM_INS_ADR or adr.size != 2
            or {guard.address, adr.address, ins.address} & landings
            or {cmp.address, guard.address, adr.address, ins.address} & in_it):
        return None
    if len(ins.operands) != 2 or ins.operands[0].reg != A.ARM_REG_PC or ins.writeback:
        return None
    mem = ins.operands[1]
    if (mem.type != A.ARM_OP_MEM or mem.mem.disp or mem.subtracted or mem.shift.type != A.ARM_SFT_LSL
            or mem.shift.value != 2 or mem.mem.base != adr.operands[0].reg
            or mem.mem.base == mem.mem.index or cmp.operands[0].type != A.ARM_OP_REG
            or cmp.operands[0].reg != mem.mem.index or cmp.operands[-1].type != A.ARM_OP_IMM):
        return None
    last = cmp.operands[-1].imm
    if not 0 <= last < 4096:
        return None
    address = ((adr.address + 4) & ~3) + adr.operands[1].imm
    raw = read_linked_data(image, address, 4 * (last + 1), mappings, starts)
    if raw is None:
        return None
    return {int.from_bytes(raw[i:i+4], "little") & ~1 for i in range(0, len(raw), 4)}


# Indirect-transfer narrowing (``referenced_indirect_targets``).
#
# Without a contract, an unresolved register transfer may land anywhere: the
# register can hold a code address built by arithmetic. The contract says it
# lands on a referenced instruction start (or a BL/BLX return address), and
# every referenced code address is already an entry root here. The narrowing
# only applies to a normal static link whose code addresses the scan sees:
# static REL relocations of the types below, no PC-relative arithmetic, no
# compressed initializers and no C++ exception unwinder (its landing pads are
# reached by a return-shaped PC load from data the scan does not decode).
_SHF_ALLOC = 2
_R_ARM_ABS32, _R_ARM_TARGET1 = 2, 38
# Direct branches, absolute words, MOVW/MOVT halves, PC-relative ADR/LDR forms
# and exception-index words. GOT, SB- and PC-relative MOVW/MOVT, TARGET2, TLS
# and ALU_ABS_G* (v6-M execute-only byte assembly) can form a code address by
# arithmetic.
_NARROWABLE_RELOCATIONS = frozenset((0, 2, 10, 11, 28, 29, 30, 38, 40, 42, 43, 44, 47, 48, 51, 52, 53, 54,
                                     102, 103))
_WORD_RELOCATIONS = frozenset((_R_ARM_ABS32, _R_ARM_TARGET1))
_MOVW_RELOCATIONS = frozenset((43, 47))
_MOVT_RELOCATIONS = frozenset((44, 48))
_UNWINDER_SYMBOLS = frozenset((
    "__cxa_throw", "__cxa_rethrow", "__gxx_personality_v0", "__restore_core_regs", "restore_core_regs",
    "_Unwind_RaiseException", "__gnu_Unwind_RaiseException", "_Unwind_Resume", "__gnu_Unwind_Resume",
    "_Unwind_Resume_or_Rethrow", "__gnu_Unwind_Resume_or_Rethrow", "_Unwind_ForcedUnwind",
    "__gnu_Unwind_ForcedUnwind"))
# A DWARF unwinder reads .eh_frame and forms code addresses from its
# PC-relative (REL32) words. Without one, nothing reads them.
_DWARF_UNWINDER_SYMBOLS = frozenset((
    "__register_frame_info", "__register_frame_info_bases", "__register_frame_info_table",
    "__register_frame_info_table_bases", "__register_frame", "__register_frame_table", "_Unwind_Find_FDE",
    "__frame_state_for"))
_R_ARM_REL32 = 3
_PACKED_INITIALIZERS = ("__scatterload", "__decompress", "__iar_lz77", "__iar_packbits", "__iar_bwt")
# libgcc's ARMv6-M switch helpers return past the BL into its inline table's
# cases: LR plus twice a table entry (byte or halfword), or the word-aligned
# table base plus a word. (entry bytes, signed) per helper.
_CASE_HELPERS = {"__gnu_thumb1_case_uqi": (1, False), "__gnu_thumb1_case_sqi": (1, True),
                 "__gnu_thumb1_case_uhi": (2, False), "__gnu_thumb1_case_shi": (2, True),
                 "__gnu_thumb1_case_si": (4, True)}
_CALLEE_SAVED = frozenset((A.ARM_REG_R4, A.ARM_REG_R5, A.ARM_REG_R6, A.ARM_REG_R7, A.ARM_REG_R8,
                           A.ARM_REG_R10, A.ARM_REG_R11))
_ARITHMETIC = {getattr(A, "ARM_INS_" + name): name for name in
               "ADD ADDW SUB SUBW ORR ORN EOR BIC AND RSB LSL LSR ASR ROR ADC SBC MUL".split()}


def _static_relocations(image):
    """Relocation types by address in allocated sections, and whether any is RELA."""
    cached = getattr(image, "_entry_relocations", None)
    if cached is None:
        kinds, rela = defaultdict(set), False
        for section in image.elf.iter_sections():
            if section["sh_type"] not in ("SHT_REL", "SHT_RELA") or not section["sh_info"]:
                continue
            if not image.elf.get_section(section["sh_info"])["sh_flags"] & _SHF_ALLOC:
                continue
            if section["sh_type"] == "SHT_RELA":
                rela = True
                continue
            raw = section.data()
            for offset in range(0, len(raw) - 7, 8):
                address, info = int.from_bytes(raw[offset:offset + 4], "little"), raw[offset + 4]
                kinds[address].add(info)
        cached = image._entry_relocations = dict(kinds), rela
    return cached


def _pc_relative(ins):
    """Value of a PC-relative address computation that the scan can resolve, or None.

    Capstone decodes ADR.W as ADDW/SUBW Rd,PC,#imm, which the ADR rule misses.
    """
    ops = ins.operands
    if (ins.id == A.ARM_INS_MOV and len(ops) == 2 and ops[1].type == A.ARM_OP_REG
            and ops[1].reg == A.ARM_REG_PC and ops[0].reg != A.ARM_REG_PC):
        return (ins.address + 4) & _MASK
    if (ins.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW) and len(ops) == 3
            and ops[1].type == A.ARM_OP_REG and ops[1].reg == A.ARM_REG_PC and ops[2].type == A.ARM_OP_IMM
            and ops[0].reg != A.ARM_REG_PC):
        base = (ins.address + 4) & ~3
        return (base - ops[2].imm if ins.id in (A.ARM_INS_SUB, A.ARM_INS_SUBW) else base + ops[2].imm) & _MASK
    return None


def _unresolved_pc_read(ins):
    """A data read of PC outside the forms the entry scan resolves (PIC arithmetic)."""
    read, written = ins.regs_access()
    if A.ARM_REG_PC not in read or A.ARM_REG_PC in written:
        return False  # PC writes are computed transfers, handled separately
    if ins.id in (A.ARM_INS_ADR, A.ARM_INS_B, A.ARM_INS_BL, A.ARM_INS_BLX, A.ARM_INS_BX, A.ARM_INS_CBZ,
                  A.ARM_INS_CBNZ, A.ARM_INS_TBB, A.ARM_INS_TBH, A.ARM_INS_SVC, A.ARM_INS_BKPT, A.ARM_INS_IT):
        return False
    if _pc_relative(ins) is not None:
        return False
    mem = ins.operands[-1] if ins.operands else None
    # A literal load; its word is in the loaded-segment scan.
    return not (mem is not None and mem.type == A.ARM_OP_MEM and mem.mem.base == A.ARM_REG_PC
                and not mem.mem.index)


def _relocated_values(image, functions):
    """Values of relocated words and relocated MOVW/MOVT pairs (link-time references)."""
    kinds = _static_relocations(image)[0]
    values = set()
    for address, types in kinds.items():
        if types & _WORD_RELOCATIONS:
            try:
                values.add(int.from_bytes(image.read(address, 4), "little") & ~1)
            except ValueError:
                pass
    for _, _, body in functions:
        order = sorted(body)
        for index, pc in enumerate(order):
            ins = body[pc]
            # Capstone reports MOVW as MOV with an immediate.
            if ins.id not in (A.ARM_INS_MOV, A.ARM_INS_MOVW) or not kinds.get(pc, set()) & _MOVW_RELOCATIONS:
                continue
            reg = ins.operands[0].reg
            for later in order[index + 1:index + 9]:
                high = body[later]
                if high.id == A.ARM_INS_MOVT and high.operands[0].reg == reg:
                    if kinds.get(later, set()) & _MOVT_RELOCATIONS:
                        values.add(((ins.operands[1].imm & 0xffff) | ((high.operands[1].imm & 0xffff) << 16)) & ~1)
                    break
    return values


def _eh_frame_word(image, address):
    """Whether the four bytes at ``address`` lie in an allocated ``.eh_frame`` section."""
    return any(section.name == ".eh_frame" and section["sh_flags"] & _SHF_ALLOC
               and section["sh_addr"] <= address and address + 4 <= section["sh_addr"] + section["sh_size"]
               for section in image.elf.iter_sections())


def _narrowing_refusal(image, functions, possible, refined=False):
    """Why the image is not a static link whose code addresses the scan sees, or None.

    With ``refined`` (catalog train 2, the six direct-services kernels) a
    REL32 word in ``.eh_frame`` (DWARF call-frame information that some
    assembly or library objects carry beside the EHABI tables) is admitted
    when no DWARF unwinder is linked: only such an unwinder reads it.
    """
    kinds, rela = _static_relocations(image)
    if rela:
        return "rela_relocations"
    if not kinds:
        return "no_static_relocations"
    dwarf_unwinder = not refined or bool(image.symbols.keys() & _DWARF_UNWINDER_SYMBOLS)
    for address in sorted(kinds):
        for kind in sorted(kinds[address]):
            if kind == _R_ARM_REL32 and not dwarf_unwinder and _eh_frame_word(image, address):
                continue
            if kind not in _NARROWABLE_RELOCATIONS:
                return f"relocation_type:{kind}@{address:#x}"
        if _R_ARM_TARGET1 in kinds[address]:
            # GNU ld's arm-none-eabi default resolves TARGET1 as ABS32. A
            # --target1-rel word holds an offset, not a code address.
            try:
                word = int.from_bytes(image.read(address, 4), "little")
            except ValueError:
                word = None
            if word not in (0, _MASK) and (word is None or word & ~1 not in possible):
                return f"relocation_type:{_R_ARM_TARGET1}@{address:#x}"
    names = image.symbols.keys()
    if names & _UNWINDER_SYMBOLS:
        return "exception_unwinder"
    if any(name.startswith(_PACKED_INITIALIZERS) for name in names):
        return "packed_initializer"
    for _, _, body in functions:
        for pc, ins in body.items():
            if _unresolved_pc_read(ins):
                return f"pc_relative_arithmetic@{pc:#x}"
    return None


def _def_kind(ins, reg, follow_lr=False):
    """How ``ins`` defines ``reg``: None (no write), 'load', 'constant', ('copy', src) or 'other'.

    A copy of LR is followed only with ``follow_lr`` (catalog train 2).
    """
    ops = ins.operands
    if ins.id in (A.ARM_INS_POP, A.ARM_INS_LDM):
        listed = {op.reg for op in ops[0 if ins.id == A.ARM_INS_POP else 1:]}
        if reg in listed:
            return "load"
        return None if reg not in ins.regs_access()[1] and not (ins.writeback and ops[0].reg == reg) else "other"
    if ins.id == A.ARM_INS_LDRD and reg in {op.reg for op in ops[:2]}:
        return "load"
    if ins.id == A.ARM_INS_LDR and ops and ops[0].reg == reg and ops[1].type == A.ARM_OP_MEM:
        return "constant" if ops[1].mem.base == A.ARM_REG_PC else "load"
    written = set(ins.regs_access()[1])
    if ins.writeback:
        written.update(op.mem.base for op in ops if op.type == A.ARM_OP_MEM)
    if reg not in written:
        return None
    if not ops or ops[0].type != A.ARM_OP_REG or ops[0].reg != reg:
        return "other"  # e.g. base writeback onto the tracked register
    if ins.id in (A.ARM_INS_MOVW, A.ARM_INS_ADR) or _pc_relative(ins) is not None:
        return "constant"
    if ins.id == A.ARM_INS_MOVT:
        return "movt"
    if ins.id in (A.ARM_INS_MOV, A.ARM_INS_MVN) and len(ops) == 2 and ops[1].type == A.ARM_OP_IMM:
        return "constant"
    # With ``follow_lr`` a copy of LR is followed like any other: LR from the
    # entry is the active call's return address, a load gives a pointer
    # (RT-Thread -O2 tail-calls a device's read hook as ldr lr; mov ip, lr;
    # pop {.., lr}; bx ip), and LR written by a BL (a finished call's return
    # address) refuses.
    if (ins.id == A.ARM_INS_MOV and len(ops) == 2 and ops[1].type == A.ARM_OP_REG
            and ops[1].shift.type == A.ARM_SFT_INVALID
            and ops[1].reg not in (A.ARM_REG_PC, A.ARM_REG_SP)
            and (follow_lr or ops[1].reg != A.ARM_REG_LR)):
        return ("copy", ops[1].reg)
    # Setting or clearing the Thumb bit (GCC's computed goto) keeps the address.
    if (ins.id in (A.ARM_INS_ORR, A.ARM_INS_BIC) and len(ops) == 3 and ops[1].type == A.ARM_OP_REG
            and ops[1].shift.type == A.ARM_SFT_INVALID and ops[2].type == A.ARM_OP_IMM and ops[2].imm == 1
            and ops[1].reg not in (A.ARM_REG_PC, A.ARM_REG_SP, A.ARM_REG_LR)):
        return ("copy", ops[1].reg)
    return "other"


def _slot(ins):
    """(base, offset) of a plain word LDR or STR with an immediate offset, or None."""
    ops = ins.operands
    if (ins.id not in (A.ARM_INS_LDR, A.ARM_INS_STR) or len(ops) != 2 or ops[1].type != A.ARM_OP_MEM
            or ins.writeback or ops[1].mem.index or ops[1].mem.base == A.ARM_REG_PC):
        return None
    return ops[1].mem.base, -ops[1].mem.disp if ops[1].subtracted else ops[1].mem.disp


def _stacked_return(body, entry, pc, aapcs_calls):
    """Addresses that must not be entered if LDR PC,[SP],#N at ``pc`` pops the LR saved at entry, or None.

    libgcc's soft-float compares save LR with STR LR,[SP,#-N]! as their first
    instruction and return with LDR PC,[SP],#N. The pop returns only if the
    word it loads is that saved LR: a straight line from the save to the pop
    that does not touch SP or write PC (an AAPCS call returns with SP intact)
    and that nothing enters except at the save. Any other PC load from the
    stack (for example a pushed computed address) stays a computed jump.
    """
    ins, first = body[pc], body.get(entry)
    ops = ins.operands
    if (ins.id != A.ARM_INS_LDR or not ins.writeback or len(ops) != 3 or ops[0].reg != A.ARM_REG_PC
            or ops[1].type != A.ARM_OP_MEM or ops[1].mem.base != A.ARM_REG_SP or ops[1].mem.index
            or ops[1].mem.disp or ops[2].type != A.ARM_OP_IMM or ops[2].imm <= 0 or ops[2].subtracted
            or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) or first is None or pc == entry):
        return None
    save = first.operands
    if (first.id != A.ARM_INS_STR or not first.writeback or len(save) != 2 or save[0].reg != A.ARM_REG_LR
            or save[1].type != A.ARM_OP_MEM or save[1].mem.base != A.ARM_REG_SP or save[1].mem.index
            or (-save[1].mem.disp if not save[1].subtracted else save[1].mem.disp) != ops[2].imm
            or first.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID)):
        return None
    guarded, cursor = {pc}, entry + first.size
    while cursor != pc:
        step = body.get(cursor)
        if step is None or cursor > pc:
            return None
        read, written = step.regs_access()
        if (A.ARM_REG_SP in read or A.ARM_REG_SP in written or step.writeback
                or (A.ARM_REG_PC in written and not (aapcs_calls and step.id == A.ARM_INS_BL))):
            return None
        guarded.add(cursor)
        cursor += step.size
    return guarded


def _pushed_into_pc(body, ends, pc, aapcs_calls):
    """(push address, pushed register, guarded addresses) for a stack pop into PC at ``pc``, or None.

    When a PUSH reaches the pop on a straight line that leaves SP alone (an
    AAPCS call returns with SP intact), the word popped into PC is the
    register that PUSH stored at the same position: LR for an ordinary
    epilogue. Nothing may enter the line after the PUSH. None: no such
    PUSH, so the pop stays an ABI return as before.
    """
    ins = body[pc]
    if ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
        return None
    if ins.id == A.ARM_INS_POP:
        popped = [op.reg for op in ins.operands]
    elif is_single_pop_pc(ins):
        popped = [A.ARM_REG_PC]
    else:
        return None
    if popped[-1] != A.ARM_REG_PC:
        return None
    guarded, cursor = {pc}, pc
    while True:
        prev = ends.get(cursor)
        if prev is None or not _falls_through(prev) or prev.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
            return None
        if prev.id == A.ARM_INS_PUSH:
            pushed = [op.reg for op in prev.operands]
            if len(popped) > len(pushed):
                return None
            return prev.address, pushed[len(popped) - 1], guarded
        read, written = prev.regs_access()
        if (A.ARM_REG_SP in read or A.ARM_REG_SP in written or prev.writeback or prev.id == A.ARM_INS_IT
                or (A.ARM_REG_PC in written and not (aapcs_calls and prev.id == A.ARM_INS_BL))):
            return None
        guarded.add(prev.address)
        cursor = prev.address


def _referenced_target(body, pc, branches, ends, aapcs_calls=False, r9_saved=False, literals=None, reg=None,
                       predicated=frozenset(), refined=False):
    """True unless a modelled path visibly computes the transfer register.

    This is a check for visible contract violations, not part of the proof
    that the narrowed root set is complete. It walks every intra-function
    predecessor path backwards (fall-through, local branch and decoded table
    edges) to the register's definitions (``reg`` before ``pc`` if given). A load from memory, a constant the
    entry scan sees (MOV, MOVW or MOVW/MOVT, literal, ADR), an incoming register
    at the function entry, and an AAPCS call that preserves a callee-saved
    register are accepted. A register copy, a Thumb-bit ORR/BIC #1 and a
    reload of a word that this function stored are followed: a frame spill
    to the same base and offset, or a global whose address each access
    reloads from a literal (-O0). Any other definition (ADD, SUB, ORR,
    shifts, a lone MOVT, a caller-saved register across a call, an
    unmodelled write) refuses. Entry roots are not merge points: the
    contract restricts the register they supply. ``predicated`` names
    instructions that an IT block the decoder did not see may skip (unsized
    code decoded one instruction at a time); they count as conditional.
    ``refined`` (catalog train 2) follows a copy of LR (``_def_kind``).
    """
    context = (body, branches, ends, aapcs_calls, r9_saved, literals or {}, predicated, refined)
    stack, seen = [(pc, ("reg", reg if reg is not None else _register_target(body[pc])))], set()
    while stack:
        cursor, tracked = stack.pop()
        if (cursor, tracked) in seen:
            continue
        seen.add((cursor, tracked))
        preds = [body[src] for src in branches.get(cursor, ()) if src in body]
        prev = ends.get(cursor)
        if prev is not None and _falls_through(prev):
            preds.append(prev)
        for prev in preds:
            follow = _back(prev, tracked, context)
            if follow is False:
                return False
            for item in follow:
                stack.append((prev.address, item))
    return True


def _base_literal(ins, reg, context):
    """The literal-pool value ``reg`` holds before ``ins`` on its straight-line block, or None."""
    body, branches, ends, _, _, literals, predicated, refined = context
    cursor = ins.address
    for _ in range(32):
        if any(src in body for src in branches.get(cursor, ())):
            return None  # a merge: the base may differ by path
        prev = ends.get(cursor)
        if prev is None or not _falls_through(prev):
            return None
        if prev.id in _CALLS:
            if reg not in _CALLEE_SAVED or not context[3]:
                return None
        else:
            kind = _def_kind(prev, reg, refined)
            if kind is not None:
                if kind != "constant" or _conditional(prev, predicated):
                    return None
                return literals.get(prev.address)
        cursor = prev.address
    return None


def _conditional(ins, predicated):
    return ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) or ins.address in predicated


def _back(prev, tracked, context):
    """What to track before ``prev``: a tuple of items (empty: accepted), or False."""
    body, branches, ends, aapcs_calls, r9_saved, literals, predicated, refined = context
    if tracked[0] == "global":
        # A word at a literal address: a store through any base that holds the
        # same literal defines it. A callee may also write it (the documented
        # residual): keep looking for this function's own stores.
        slot = _slot(prev)
        if prev.id == A.ARM_INS_STR and slot is not None:
            value = _base_literal(prev, slot[0], context)
            if value is not None and (value + slot[1]) & _MASK == tracked[1]:
                source = ("reg", prev.operands[0].reg)
                conditional = _conditional(prev, predicated)
                return (source, tracked) if conditional else (source,)
        return (tracked,)
    if tracked[0] == "slot":
        _, base, offset = tracked
        if prev.id in _CALLS:
            preserved = base == A.ARM_REG_SP or (aapcs_calls and base in _CALLEE_SAVED)
            return (tracked,) if preserved else ()
        if _slot(prev) == (base, offset) and prev.id == A.ARM_INS_STR:
            source = ("reg", prev.operands[0].reg)
            conditional = _conditional(prev, predicated)
            return (source, tracked) if conditional else (source,)
        written = set(prev.regs_access()[1])
        if prev.writeback:
            written.update(op.mem.base for op in prev.operands if op.type == A.ARM_OP_MEM)
        if prev.id in (A.ARM_INS_POP, A.ARM_INS_PUSH, A.ARM_INS_LDM):
            written.add(A.ARM_REG_SP if prev.id != A.ARM_INS_LDM else prev.operands[0].reg)
        if base in written:
            # The base was set here: a literal names a global, followed by
            # address. Otherwise the stored word is no longer named: accept
            # it as a load.
            value = literals.get(prev.address) if _def_kind(prev, base, refined) == "constant" else None
            unconditional = not _conditional(prev, predicated)
            return (("global", (value + offset) & _MASK),) if value is not None and unconditional else ()
        return (tracked,)
    reg = tracked[1]
    if prev.id in _CALLS:
        if aapcs_calls and (reg in _CALLEE_SAVED or (r9_saved and reg == A.ARM_REG_R9)):
            return (tracked,)
        return False  # a caller-saved register across a call is unspecified
    if prev.id in _BRANCHES or prev.id == A.ARM_INS_IT:
        return (tracked,)
    kind = _def_kind(prev, reg, refined)
    if kind is None:
        return (tracked,)
    conditional = _conditional(prev, predicated)
    skipped = (tracked,) if conditional else ()  # a predicated write may be skipped
    if kind == "load":
        slot = _slot(prev)
        if slot is None:
            return skipped
        value = _base_literal(prev, slot[0], context)
        if value is not None:
            return (("global", (value + slot[1]) & _MASK),) + skipped
        return (("slot", *slot),) + skipped
    if kind == "constant":
        return skipped
    if kind == "movt":
        # Only MOVW;MOVT of one register on one path materializes an address.
        low = ends.get(prev.address)
        if (conditional or low is None or low.id not in (A.ARM_INS_MOV, A.ARM_INS_MOVW)
                or low.operands[-1].type != A.ARM_OP_IMM or low.operands[0].reg != reg
                or _conditional(low, predicated)
                or any(src in body for src in branches.get(prev.address, ()))):
            return False
        return ()
    if isinstance(kind, tuple):
        return (("reg", kind[1]),) + skipped
    return False


def _code_arithmetic(runs, literals, roots_of, relocations, aapcs_calls, refined=False):
    """Scan straight-line runs for code addresses formed by arithmetic.

    Returns (roots, mixed): every code address that arithmetic computes from
    known constants (for example MOVW 0x8003; ADDS #2), which becomes a root
    whatever route the value takes later; and the first instruction that
    combines a relocated code reference with an unknown operand (a label
    difference or base-plus-offset code pointer), or None.
    """
    found, mixed = set(), None
    for insns in runs:
        regs, refs, after = {}, set(), None
        for pc in sorted(insns):
            ins = insns[pc]
            if pc != after:
                regs, refs = {}, set()
            after = pc + ins.size if _falls_through(ins) else None
            ops = ins.operands
            dest = ops[0].reg if ops and ops[0].type == A.ARM_OP_REG else None
            value, ref = None, False
            if ins.id in _CALLS:
                keep = _CALLEE_SAVED if aapcs_calls else ()
                regs = {r: v for r, v in regs.items() if r in keep}
                refs &= set(keep)
                continue
            relative = _pc_relative(ins)
            if relative is not None or ins.id == A.ARM_INS_ADR:
                value = relative if relative is not None else ((pc + 4) & ~3) + ops[-1].imm
                ref = True
            elif ins.id in (A.ARM_INS_MOV, A.ARM_INS_MOVW, A.ARM_INS_MVN) and len(ops) == 2:
                if ops[1].type == A.ARM_OP_IMM:
                    value = ops[1].imm & _MASK if ins.id != A.ARM_INS_MVN else ~ops[1].imm & _MASK
                    ref = bool(relocations.get(pc, set()) & _MOVW_RELOCATIONS)
                elif (ins.id == A.ARM_INS_MOV and ops[1].type == A.ARM_OP_REG
                      and ops[1].shift.type == A.ARM_SFT_INVALID):
                    value, ref = regs.get(ops[1].reg), ops[1].reg in refs
            elif ins.id == A.ARM_INS_MOVT and len(ops) == 2 and dest in regs:
                value = (regs[dest] & 0xffff) | ((ops[1].imm & 0xffff) << 16)
                ref = dest in refs or bool(relocations.get(pc, set()) & _MOVT_RELOCATIONS)
            elif ins.id == A.ARM_INS_LDR and len(ops) == 2 and ops[1].type == A.ARM_OP_MEM \
                    and ops[1].mem.base == A.ARM_REG_PC and not ops[1].mem.index:
                value = literals.get(pc)
                address = ((pc + 4) & ~3) + ops[1].mem.disp
                ref = value is not None and bool(relocations.get(address, set()) & _WORD_RELOCATIONS)
            elif ins.id in _ARITHMETIC and dest is not None and len(ops) in (2, 3):
                sources = ops[1:] if len(ops) == 3 else ops
                values = [op.imm & _MASK if op.type == A.ARM_OP_IMM else
                          regs.get(op.reg) if op.type == A.ARM_OP_REG and op.shift.type == A.ARM_SFT_INVALID
                          else None for op in sources]
                ref = any(op.type == A.ARM_OP_REG and op.reg in refs for op in sources)
                if ref and None in values and mixed is None and any(
                        op.type == A.ARM_OP_REG and op.reg in refs and regs.get(op.reg) is not None
                        and roots_of(regs[op.reg]) for op in sources) and not (
                        refined and ins.id in _COMPARING and _only_compared(insns, ins, dest)):
                    mixed = pc
                if None not in values and ins.id not in (A.ARM_INS_ADC, A.ARM_INS_SBC):
                    value = _arith(_ARITHMETIC[ins.id], *values)
                    if value is not None and roots_of(value):
                        found.add(value & ~1)
            written = set(ins.regs_access()[1])
            if ins.id in (A.ARM_INS_POP, A.ARM_INS_LDM):
                written.update(op.reg for op in ops)
            if ins.id == A.ARM_INS_LDRD:
                written.update(op.reg for op in ops[:2])
            if ins.writeback:
                written.update(op.mem.base for op in ops if op.type == A.ARM_OP_MEM)
            for reg in written:
                regs.pop(reg, None)
                refs.discard(reg)
            if (value is not None and dest is not None and A.ARM_REG_R0 <= dest <= A.ARM_REG_R12
                    and ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID)):
                regs[dest] = value & _MASK
                if ref:
                    refs.add(dest)
            if ins.id == A.ARM_INS_IT:
                after = None
    return found, mixed


# A difference or XOR of two words that is only compared with zero tests
# them for equality (GCC's SUBS; CLZ; LSRS #5 for ``a == b``).
_COMPARING = frozenset((A.ARM_INS_SUB, A.ARM_INS_SUBW, A.ARM_INS_RSB, A.ARM_INS_EOR))
_ZERO_TESTS = frozenset((A.ARM_INS_CLZ, A.ARM_INS_CMP, A.ARM_INS_CMN, A.ARM_INS_TST, A.ARM_INS_TEQ))


def _only_compared(insns, ins, reg):
    """Whether ``reg``, written by ``ins``, is read only by zero tests (CLZ, CMP, CMN, TST, TEQ) on the
    straight line after ``ins`` until an unconditional write replaces it.

    CLZ maps the word to a count of 0 to 32, which is no code address.
    Any other read, a call, a branch, an IT block or the end of the line
    before the replacement counts as another use.
    """
    if reg is None or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
        return False
    cursor = ins.address + ins.size
    while True:
        nxt = insns.get(cursor)
        if (nxt is None or nxt.id in _CALLS or nxt.id in _BRANCHES or nxt.id == A.ARM_INS_IT
                or nxt.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) or not _falls_through(nxt)):
            return False
        read, written = nxt.regs_access()
        if reg in read and nxt.id not in _ZERO_TESTS:
            return False
        if reg in written:
            return True
        cursor += nxt.size


def _arith(name, *values):
    if len(values) == 1:
        return None
    a, b = values
    if name in ("ADD", "ADDW"):
        return (a + b) & _MASK
    if name in ("SUB", "SUBW"):
        return (a - b) & _MASK
    if name == "RSB":
        return (b - a) & _MASK
    if name == "ORR":
        return a | b
    if name == "ORN":
        return a | (~b & _MASK)
    if name == "EOR":
        return a ^ b
    if name == "BIC":
        return a & ~b & _MASK
    if name == "AND":
        return a & b
    if name == "MUL":
        return (a * b) & _MASK
    if name == "LSL":
        return (a << (b & 0xff)) & _MASK if b & 0xff < 32 else 0
    if name == "LSR":
        return a >> (b & 0xff) if b & 0xff < 32 else 0
    if name == "ASR":
        return ((a - (1 << 32) if a >> 31 else a) >> min(b & 0xff, 31)) & _MASK
    if name == "ROR":
        n = b & 31
        return ((a >> n) | (a << (32 - n))) & _MASK
    return None


def _case_table(image, ins, body, landings, helpers, mappings, starts):
    """Cases of BL __gnu_thumb1_case_* after CMP R0,#N; BHI, read from immutable flash, or None."""
    before = {i.address + i.size: i for i in body.values()}
    guard = before.get(ins.address)
    cmp = before.get(guard.address) if guard is not None else None
    if (cmp is None or cmp.id != A.ARM_INS_CMP or guard.id != A.ARM_INS_B or guard.cc != A.ARM_CC_HI
            or {guard.address, ins.address} & landings or cmp.operands[0].type != A.ARM_OP_REG
            or cmp.operands[0].reg != A.ARM_REG_R0 or cmp.operands[-1].type != A.ARM_OP_IMM
            or not 0 <= cmp.operands[-1].imm < 4096):
        return None
    size, signed = helpers[ins.operands[-1].imm & 0xffffffff]
    count = cmp.operands[-1].imm + 1
    lr = ins.address + ins.size
    base = lr if size < 4 else (lr + 3) & ~3
    raw = read_linked_data(image, base, size * count, mappings, starts)
    if raw is None:
        return None
    entries = [int.from_bytes(raw[i:i + size], "little", signed=signed) for i in range(0, len(raw), size)]
    if size < 4:
        return {(lr + 2 * entry) & 0xffffffff for entry in entries}
    return {(base + entry) & 0xfffffffe for entry in entries}


def entry_points(image, functions, *, global_arguments=False, immutable_literals=False, immutable_fields=False,
                 referenced_indirect_targets=False, aapcs_calls=False):
    """Return (entry roots, mapping symbols, local branch predecessors).

    With ``global_arguments`` the roots must cover every arrival at a sized
    instruction that is not a modelled edge, or the result names every
    instruction. ``referenced_indirect_targets`` (with ``immutable_literals``)
    admits an unresolved register transfer that visibly loads its target: the
    contract puts the target among the roots already. Under that narrowing a
    loaded word or a MOVW/MOV immediate names code only when the link
    relocated it; any other number equal to a code address is data.
    A register transfer in unsized code is resolved from its straight-line
    literal, or bounded by the contract like one in sized code. If the image
    supplies ``record_entry_scan(options, scan)``, it receives the completed
    global scan's option values, scope, fallback reason and admitted targets.

    The refinements of catalog train 2 (the unrelocated-number rule, LR
    copies, unsized-code decoding and transfers, the zero-compare rule and
    ``.eh_frame`` REL32 words) apply to the six direct-services kernels only
    (``literals.direct_services_kernel``). FreeRTOS images and images with
    no kernel keep catalog train 1's scan.
    """
    from .caller_facts import computed_jump, it_members, literal_words, readonly_fields, call_jump_tables

    refined = direct_services_kernel(image)

    points = {image.elf["e_entry"] & ~1}
    mappings, branches = defaultdict(set), defaultdict(set)
    helpers = {}
    for name, symbols in image.symbols.items():
        kind = name.partition(".")[0]
        for address, _, _ in symbols:
            if kind in ("$a", "$d", "$t"):
                mappings[address].add(kind)
            else:
                points.add(address & ~1)
                if name in _CASE_HELPERS:
                    helpers[address & ~1] = _CASE_HELPERS[name]
    sized = {pc for _, _, body in functions for pc in body}
    covered = {half for _, _, body in functions for pc, ins in body.items()
               for half in range(pc, pc + ins.size, 2)}
    gaps, unsized_inside = _uncovered(image, covered, mappings, points, canonical=global_arguments and refined)
    possible = sized | gaps.keys()
    entries_by_low_word = defaultdict(list)
    for pc in possible:
        entries_by_low_word[pc & 0xffff].append(pc)
    # A referenced address inside a decoded 32-bit instruction (sized, or
    # unsized code decoded from its ``$t`` mark) executes a
    # different instruction stream: follow it like an unsized fragment. Aligned
    # words (vector tables, pointer data), relocated words and MOVW/MOVT pairs,
    # ADR and PC-relative values, direct branches and proven indirect or table
    # destinations can name such an address. An unrelocated unaligned word or
    # a MOVW immediate inside an instruction is taken as data: those values are
    # possible code pointers only where they name an instruction start.
    inside = {}
    if global_arguments:
        for _, _, body in functions:
            end = max((pc + ins.size for pc, ins in body.items()), default=0)
            for pc, ins in body.items():
                if ins.size == 4 and pc + 2 not in possible:
                    inside[pc + 2] = end
        inside.update(unsized_inside)
    fragments = {**inside, **gaps}
    scan = {"mode": "entries", "narrowing": None, "admitted": []}
    narrow = False
    if global_arguments:
        if not referenced_indirect_targets:
            scan["narrowing"] = "contract_not_declared"
        elif not immutable_literals:
            scan["narrowing"] = "requires_immutable_literals"
        else:
            scan["narrowing"] = _narrowing_refusal(image, functions, possible, refined) or "allowed"
            narrow = scan["narrowing"] == "allowed"
    # Packed literals and vector words can enter an instruction in a named
    # function or an unsized fragment, including the middle of that fragment.
    # Under the narrowing the link's relocations are complete, so a loaded word
    # is a code reference only when it is relocated. Any other word that
    # equals a code address (a string, a baud rate, a literal number) is data,
    # and so is an unrelocated MOVW/MOV immediate (``transfers``): a program
    # names code at an address with no symbol only through a symbol plus an
    # offset, which the link relocates, and every symbol is an entry anyway.
    # ``deferred`` keeps what such numbers name, and withdrawing the narrowing
    # makes those addresses entries again.
    proven = None
    if narrow and refined:
        proven = {address for address, types in _static_relocations(image)[0].items() if types & _WORD_RELOCATIONS}
    deferred = defaultdict(set)
    for load in image.loads:
        start, length, base = load["p_offset"], load["p_filesz"], load["p_vaddr"]
        data = image.data[start:start + length]
        for i in range(length - 3):
            target = int.from_bytes(data[i:i + 4], "little") & ~1
            if target in possible or (target in inside and (base + i) % 4 == 0):
                if proven is None or base + i in proven:
                    points.add(target)
                else:
                    deferred[base + i].add(target)
    if inside:
        points.update(_relocated_values(image, functions) & inside.keys())

    def withdraw(reason):
        """Withdraw the narrowing; return the addresses unproven words name, now entries."""
        nonlocal narrow
        narrow = False
        scan["narrowing"] = reason
        restored = set().union(*deferred.values())
        deferred.clear()
        points.update(restored)
        return restored
    def finish(roots):
        record = getattr(image, "record_entry_scan", None)
        if global_arguments and record is not None:
            options = dict(immutable_literals=bool(immutable_literals), immutable_fields=bool(immutable_fields),
                           referenced_indirect_targets=bool(referenced_indirect_targets), aapcs_calls=bool(aapcs_calls))
            record(options, scan)
        return roots, mappings, branches

    def whole(reason):
        scan.update(mode="whole_image", reason=reason)
        return finish(possible | points)

    def transfers(ins):
        if ins.id in _BRANCHES or ins.id == A.ARM_INS_BL:
            return (ins.operands[-1].imm & 0xffffffff,)
        if ins.id == A.ARM_INS_ADR:
            imm = ins.operands[-1].imm
            return imm & ~1, (((ins.address + 4) & ~3) + imm) & ~1
        # Outside the narrowing these values matter only for an unresolved
        # transfer, which already names every instruction.
        value = _pc_relative(ins) if narrow else None
        if value is not None:
            return (value & ~1,)
        if ins.id in (A.ARM_INS_MOVW, A.ARM_INS_MOV) and ins.operands[-1].type == A.ARM_OP_IMM:
            # A numeric function pointer may have no relocation, symbol or
            # literal word. Its low half can be set well before MOVT or BX.
            # Keep every possible instruction address with those low bits.
            named = entries_by_low_word.get(ins.operands[-1].imm & 0xfffe, ())
            if narrow and refined and named and not _static_relocations(image)[0].get(ins.address, set()) & _MOVW_RELOCATIONS:
                # Under the narrowing an unrelocated immediate is a number (a
                # ztest line number such as MOVW r1,#1301), as for data words.
                deferred[("number", ins.address)].update(named)
                return ()
            return named
        return ()

    # TBB/TBH add an unsigned scaled table entry to PC+4 even when the
    # table base is a different register. Bound the destinations when a
    # complete immutable table cannot be recovered.
    def table_range(ins):
        limit = 0xff if ins.id == A.ARM_INS_TBB else 0xffff
        base = ins.address + 4
        return {pc for pc in possible if ((pc - base) & 0xffffffff) <= 2 * limit}

    def ordinary_return(ins):
        return (ins.id == A.ARM_INS_MOV and ins.operands[0].reg == A.ARM_REG_PC
                and ins.operands[1].type == A.ARM_OP_REG and ins.operands[1].reg == A.ARM_REG_LR)

    def switch_helper(ins):
        """Every possible case of a BL to a libgcc ARMv6-M switch helper, or None (unbounded)."""
        size, signed = helpers[ins.operands[-1].imm & 0xffffffff]
        if size == 4:
            return None
        span = 1 << (8 * size)
        lo, hi = (-span // 2, span // 2 - 1) if signed else (0, span - 1)
        lr = ins.address + ins.size
        return {pc for pc in possible if lr + 2 * lo <= pc <= lr + 2 * hi}

    r9_saved = False
    if narrow:
        from ..common.abi import _r9_is_callee_saved
        r9_saved = _r9_is_callee_saved(image)
    indirect = []
    stacked = []
    popped = []
    switches = []
    pc_loads = []
    cases = []
    readonly_word = readonly_fields(image) if immutable_fields else None
    starts = sorted(mappings)
    for entry, _, body in functions:
        points.add(entry)
        literals = ends_of = None
        table_sites, loads = [], []
        for pc, ins in body.items():
            if _register_target(ins) is not None:
                if literals is None:
                    literals = literal_words(image, body, mappings, starts) if immutable_literals else {}
                indirect.append((pc, body, literals))
            elif global_arguments and computed_jump(ins) and not ordinary_return(ins):
                saved = _stacked_return(body, entry, pc, aapcs_calls)
                if saved is not None:
                    # Pops the LR this function saved at its entry unless
                    # something enters between the save and the pop.
                    stacked.append((pc, saved))
                elif ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH):
                    table_sites.append(pc)
                elif immutable_literals and ins.id == A.ARM_INS_LDR:
                    loads.append(ins)
                else:
                    # Includes loads and arithmetic that write PC directly.
                    return whole(f"computed_jump@{pc:#x}")
            elif global_arguments and (ins.id == A.ARM_INS_POP or is_single_pop_pc(ins)):
                if ends_of is None:
                    ends_of = {i.address + i.size: i for i in body.values()}
                source = _pushed_into_pc(body, ends_of, pc, aapcs_calls)
                if source is not None and source[1] != A.ARM_REG_LR:
                    popped.append((pc, body, ends_of, *source))
            elif (global_arguments and ins.id == A.ARM_INS_BL
                  and (ins.operands[-1].imm & 0xffffffff) in helpers):
                # The helper returns past the BL into its inline table's cases.
                cases.append((ins, body))
            for target in transfers(ins):
                if ins.id in _BRANCHES:
                    branches[target].add(pc)
                else:
                    points.add(target)
            after = pc + ins.size
            if after in gaps and _falls_through(ins):
                points.add(after)

        if table_sites:
            switches.append((table_sites, body, it_members(body)))
        if loads:
            pc_loads.append((loads, {i.address + i.size: i for i in body.values()}, it_members(body)))

    def literals_of(body):
        return literal_words(image, body, mappings, starts) if immutable_literals else {}

    candidates = possible | inside.keys()
    roots_of = candidates.__contains__
    relocations = _static_relocations(image)[0] if narrow else {}
    sized_literals = None
    if narrow:
        # A code address computed from constants is a root wherever the value
        # travels. Combining a relocated code address with an unknown operand
        # is the kind of address arithmetic the contract rules out.
        sized_literals = {pc: value for _, _, body in functions
                          for pc, value in literal_words(image, body, mappings, starts).items()}
        found, mixed = _code_arithmetic(
            [body for _, _, body in functions], sized_literals,
            lambda value: roots_of(value & ~1), relocations, aapcs_calls, refined)
        if mixed is not None:
            withdraw(f"code_address_arithmetic@{mixed:#x}")
        else:
            scan["computed_roots"] = sorted(found - points)
            points |= found

    # Linker padding after a return can decode as valid branches. Follow an
    # unsized fragment from its possible entries, at actual Thumb instruction widths.
    # A reachable transfer out of such a fragment supplies arbitrary state.
    pending = list((points | branches.keys()) & fragments.keys())
    visited = set()
    decoded = {}
    decoder = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
    decoder.detail = True
    admitted, unchecked = set(), set()
    gap_transfers, predicated = set(), set()
    combined = None
    while True:
        while pending:
            pc = pending.pop()
            if pc in visited or pc not in fragments:
                continue
            visited.add(pc)
            ins = next(decoder.disasm(image.read(pc, min(4, fragments[pc] - pc)), pc, count=1), None)
            if ins is None:
                # Resume conservatively beyond a decode gap in reachable assembly.
                if refined:
                    points.add(pc + 2)
                pending.append(pc + 2)
                continue
            # Unsized fragments decode one instruction at a time. A preceding IT
            # the decoder did not see could predicate this one.
            guarded = any(prev in fragments and image.read(prev, 2)[1] == 0xbf
                          and image.read(prev, 2)[0] & 15 for prev in range(max(0, pc - 14), pc, 2))
            if pc in gaps:
                decoded[pc] = ins  # compiled or assembled code, unlike a stream inside an instruction
                if guarded:
                    predicated.add(pc)
            if narrow and pc in gaps and _unresolved_pc_read(ins):
                pending.extend(withdraw(f"pc_relative_arithmetic@{pc:#x}") & fragments.keys())
            if global_arguments and ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH):
                targets = table_range(ins)
                points.update(targets)
                pending.extend(targets & fragments.keys())
                continue
            if global_arguments and (_register_target(ins) is not None or
                                     (computed_jump(ins) and not ordinary_return(ins))):
                if refined and pc in gaps and _register_target(ins) is not None:
                    # Assembly (a C runtime's hook or init_array call): resolved,
                    # admitted or refused below, once the fragment is decoded.
                    gap_transfers.add(pc)
                elif not (narrow and pc not in gaps
                          and (_register_target(ins) is not None or (refined and _arithmetic_pc_write(ins)))):
                    # Unbounded entry in an assembly fragment with no reaching definitions.
                    return whole(f"{'mid_instruction' if pc in inside else 'gap'}_transfer@{pc:#x}")
                else:
                    # A register transfer in a stream inside an instruction (usually a data
                    # word that equals such an address): the contract bounds its target as
                    # for any other transfer, and there is no code to check for arithmetic.
                    # An arithmetic write to PC there (often an UNPREDICTABLE encoding such
                    # as MLA PC) would form a code address, which the contract rules out.
                    unchecked.add(pc)
            successors = list(transfers(ins))
            if global_arguments and ins.id == A.ARM_INS_BL and successors[0] in helpers:
                targets = switch_helper(ins)
                if targets is None:
                    return whole(f"switch_helper@{pc:#x}")
                successors.extend(targets)
            points.update(successors)
            pending.extend(successors)
            # Retain a possible skipped arm even at a terminator if a preceding IT
            # could predicate it. A fall-through from one unsized instruction to
            # the next is no entry: ``_fragment_destination`` follows it back.
            # Into sized code, or out of a stream inside an instruction, the
            # fragment supplies arbitrary state.
            # Catalog train 1 (``refined`` false) makes every fall-through an entry.
            if guarded or _falls_through(ins):
                fall = pc + ins.size
                if not refined or pc not in gaps or fall not in gaps:
                    points.add(fall)
                pending.append(fall)
        new = set()
        added_edges = False
        if narrow and decoded:
            found, mixed = _code_arithmetic([decoded], literal_words(image, decoded, mappings, starts),
                                            lambda value: roots_of(value & ~1), relocations, aapcs_calls, refined)
            if mixed is not None:
                pending.extend(withdraw(f"code_address_arithmetic@{mixed:#x}") & fragments.keys())
            new.update(found)
        if unchecked and not narrow:
            # A transfer inside an instruction was admitted before a later
            # gap check withdrew the narrowing.
            return whole(f"mid_instruction_transfer@{min(unchecked):#x}")
        landings = points | branches.keys()
        for loads, before, in_it in pc_loads:
            for ins in loads:
                destinations = _absolute_table(image, ins, before, landings, in_it, mappings, starts)
                if destinations is None:
                    return whole(f"opaque_pc_load@{ins.address:#x}")
                new.update(destinations)
        for ins, body in cases:
            targets = _case_table(image, ins, body, landings, helpers, mappings, starts) if immutable_literals \
                else None
            if targets is None:
                targets = switch_helper(ins)
            if targets is None:
                return whole(f"switch_helper@{ins.address:#x}")
            new.update(targets)
        for table_sites, body, in_it in switches:
            bounded = call_jump_tables(image, body, points, branches, mappings, starts, in_it) if immutable_literals else {}
            for pc in table_sites:
                if pc not in bounded:
                    new.update(table_range(body[pc]))
                    continue
                # A case edge can skip the setup for a later BX or table guard.
                # Track it as an internal CFG edge so local argument analysis can
                # still propagate the switch index to that case.
                for target in bounded[pc][1]:
                    if pc not in branches[target]:
                        branches[target].add(pc)
                        added_edges = True
        admitted = set()
        ends = {}
        for pc, body, literals in indirect:
            destination = _indirect_destination(body, pc, points, branches, literals, readonly_word, refined)
            if destination is not None:
                new.add(destination & ~1)
            elif global_arguments:
                if narrow:
                    if id(body) not in ends:
                        ends[id(body)] = {ins.address + ins.size: ins for ins in body.values()}
                    if _referenced_target(body, pc, branches, ends[id(body)], aapcs_calls, r9_saved,
                                          literals, refined=refined):
                        # The contract puts the target among the roots already.
                        admitted.add(pc)
                        continue
                # An opaque transfer can bypass argument setup in any caller.
                return whole(f"register_transfer@{pc:#x}")
        if gap_transfers:
            gap_literals = literal_words(image, decoded, mappings, starts) if immutable_literals else {}
        for pc in sorted(gap_transfers):
            destination = _fragment_destination(decoded, pc, landings, gap_literals, readonly_word, predicated)
            if destination is not None:
                new.add(destination & ~1)
                continue
            if narrow:
                if combined is None or combined[0] != len(decoded):
                    combined = (len(decoded), *_combined_code(functions, decoded, branches))
                _, body, preds, ends_of = combined
                if _referenced_target(body, pc, preds, ends_of, aapcs_calls, r9_saved,
                                      {**sized_literals, **gap_literals}, predicated=frozenset(predicated),
                                      refined=True):
                    # The contract bounds it as in sized code.
                    admitted.add(pc)
                    continue
            return whole(f"gap_transfer@{pc:#x}")
        new -= points
        if not new and not added_edges and not pending:
            break
        points.update(new)
        pending.extend(new & fragments.keys())
    landings = points | branches.keys()
    for pc, guarded in stacked:
        if guarded & landings:
            if not narrow:
                return whole(f"opaque_pc_load@{pc:#x}")
            # Entered after the save (often only a data word that equals the
            # address): the load is a return or a transfer, which the
            # contract bounds like any other.
            admitted.add(pc)
    for pc, body, ends_of, push, reg, guarded in popped:
        if guarded & landings:
            continue  # entered after the PUSH: an ABI return, as before
        # PUSH Rn ... POP {PC} transfers to Rn.
        if not (narrow and _referenced_target(body, push, branches, ends_of, aapcs_calls, r9_saved,
                                              literals_of(body), reg=reg, refined=refined)):
            return whole(f"stack_transfer@{pc:#x}")
        admitted.add(pc)
    scan["admitted"] = sorted(admitted | unchecked)
    return finish(points)
