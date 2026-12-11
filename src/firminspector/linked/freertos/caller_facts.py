"""Local must-constants at ordinary linked Thumb call sites.

No profile values or callee signatures establish an argument. A forward CFG
analysis intersects incoming facts and starts external entries with no facts.
Computed intra-function transfers and incomplete decoding invalidate a function.
"""
from bisect import bisect_right
from collections import deque

from capstone import arm as A

from ..common.dwarf import guard_call_values
from ..common.thumb import is_single_pop_pc, iter_thumb_functions
from .caller_entries import entry_points as _entry_points
from .literals import read_linked_data
from .switch import decode_tables

_call_value_guard = guard_call_values


def set_call_value_guard(guard=None):
    """Use ``guard(image, pc, size, values)`` instead of the debug-information guard.

    It sees every proven call argument before it is recorded and returns the
    values to keep. ``None`` restores ``dwarf.guard_call_values``.
    """
    global _call_value_guard
    _call_value_guard = guard or guard_call_values


_MASK = 0xffffffff
_DIRECT = {A.ARM_INS_B, A.ARM_INS_BL, A.ARM_INS_CBZ, A.ARM_INS_CBNZ}
_CALLS = {A.ARM_INS_BL, A.ARM_INS_BLX}
_MOVES = {A.ARM_INS_MOV, A.ARM_INS_MOVW, A.ARM_INS_MOVT, A.ARM_INS_MVN}
_STORES = {A.ARM_INS_STR, A.ARM_INS_STRB, A.ARM_INS_STRH}
# These instructions cannot alter memory. The decoder's explicit and implicit
# write set kills any older register constants, including load destinations.
_REG_ONLY = {getattr(A, "ARM_INS_" + name) for name in
             "ADD ADDW SUB SUBW ADR CMP CMN TST TEQ AND BIC EOR ORR LSL LSR ASR ROR "
             "RSB ADC SBC MUL MLS UMULL UBFX UXTB UXTH SXTB SXTH LDR LDRB LDRH LDRSB LDRSH "
             "NOP".split()} | _MOVES
_MULTI_LOADS = {A.ARM_INS_POP, A.ARM_INS_LDM, A.ARM_INS_LDMDB}
_MULTI_STORES = {A.ARM_INS_PUSH, A.ARM_INS_STM, A.ARM_INS_STMDB}
_MODELED = _REG_ONLY | _STORES | _MULTI_LOADS | _MULTI_STORES | {A.ARM_INS_LDRD, A.ARM_INS_STRD}


def _is_tail(ins, body):
    return (ins.id == A.ARM_INS_B and ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID)
            and (ins.operands[-1].imm & _MASK) not in body)


def thumb_region_complete(entry, length, insns, maps, starts):
    pc, end = entry, entry + length
    while pc < end:
        i = bisect_right(starts, pc)
        if not i:
            return False
        mode = maps[starts[i-1]]
        limit = min(end, starts[i] if i < len(starts) else end)
        if mode == {"$d"}:
            pc = limit
            continue
        if mode != {"$t"}:
            return False
        while pc < limit:
            ins = insns.get(pc)
            if ins is None:
                return False
            pc += ins.size
        if pc != limit:
            return False
    return True


def call_jump_tables(image, insns, points, branches, maps, starts, in_it):
    decoded, _ = decode_tables(insns, points | set(branches),
                               lambda address, size: read_linked_data(image, address, size, maps, starts), in_it)
    return decoded


def literal_words(image, insns, maps, starts):
    values = {}
    for pc, ins in insns.items():
        if ins.id != A.ARM_INS_LDR or len(ins.operands) != 2:
            continue
        mem = ins.operands[1]
        if (mem.type != A.ARM_OP_MEM or mem.mem.base != A.ARM_REG_PC
                or mem.mem.index or ins.writeback):
            continue
        address = ((pc + 4) & ~3) + mem.mem.disp
        if address % 4 == 0:
            value = read_linked_data(image, address, 4, maps, starts)
            if value is not None:
                values[pc] = int.from_bytes(value, "little")
    return values


def _return(ins):
    if ins.id == A.ARM_INS_BX:
        return ins.operands[0].reg == A.ARM_REG_LR
    if ins.id == A.ARM_INS_POP:
        return any(op.reg == A.ARM_REG_PC for op in ins.operands)
    return is_single_pop_pc(ins)


def computed_jump(ins):
    if ins.id in _DIRECT or ins.id in _CALLS or _return(ins):
        return False
    if ins.id == A.ARM_INS_BX:
        return ins.operands[0].reg != A.ARM_REG_LR
    if ins.id == A.ARM_INS_POP:
        return False  # ABI stack return
    return (ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH)
            or A.ARM_REG_PC in ins.regs_access()[1])


def _shift(kind, value, amount):
    """``value`` shifted as the Arm ``kind`` does for a shift ``amount`` (unsigned 32-bit), or None."""
    if amount is None or value is None:
        return None
    if kind == "lsl":
        return (value << amount) & _MASK if amount < 32 else 0
    if kind == "lsr":
        return value >> amount if amount < 32 else 0
    if kind == "asr":
        signed = value - (1 << 32) if value & 0x80000000 else value
        return (signed >> min(amount, 31)) & _MASK
    return None


_IMMEDIATE_SHIFTS = {A.ARM_SFT_LSL: "lsl", A.ARM_SFT_LSR: "lsr", A.ARM_SFT_ASR: "asr"}


def _value(op, regs):
    if op.type == A.ARM_OP_IMM:
        return op.imm & _MASK
    if op.type == A.ARM_OP_REG and op.shift.type == A.ARM_SFT_INVALID:
        return regs.get(op.reg)
    if op.type == A.ARM_OP_REG and op.shift.type in _IMMEDIATE_SHIFTS:
        return _shift(_IMMEDIATE_SHIFTS[op.shift.type], regs.get(op.reg), op.shift.value)
    return None


# Register results that are exact functions of their two source operands.
_BINARY = {
    A.ARM_INS_LSL: lambda a, b: _shift("lsl", a, b & 0xff),
    A.ARM_INS_LSR: lambda a, b: _shift("lsr", a, b & 0xff),
    A.ARM_INS_ASR: lambda a, b: _shift("asr", a, b & 0xff),
    A.ARM_INS_MUL: lambda a, b: (a * b) & _MASK,
    A.ARM_INS_AND: lambda a, b: a & b,
    A.ARM_INS_ORR: lambda a, b: a | b,
    A.ARM_INS_EOR: lambda a, b: a ^ b,
    A.ARM_INS_BIC: lambda a, b: a & ~b & _MASK,
    A.ARM_INS_RSB: lambda a, b: (b - a) & _MASK,
}


def _step(ins, regs, stack, literals, immutable_word=None):
    if ins.id not in _MODELED:
        regs.clear()
        stack.clear()
        return
    args = ins.operands
    if ins.id in _STORES:
        # Any unmodelled store can alias the outgoing argument area.
        mem = args[1]
        if (ins.id == A.ARM_INS_STR and len(args) == 2 and
                mem.type == A.ARM_OP_MEM and mem.mem.base == A.ARM_REG_SP and
                not mem.mem.index and not ins.writeback and mem.mem.disp % 4 == 0):
            slot = mem.mem.disp
            value = _value(args[0], regs)
            if value is None:
                stack.pop(slot, None)
            else:
                stack[slot] = value
        else:
            stack.clear()
    elif ins.id in _MULTI_STORES or ins.id == A.ARM_INS_STRD:
        # The write may overlap any tracked spill, even with a non-SP base.
        stack.clear()
    result = None
    if ins.id in _MOVES and len(args) == 2:
        result = _value(args[1], regs)
        if result is not None:
            if ins.id == A.ARM_INS_MOVT:
                low = regs.get(args[0].reg)
                result = None if low is None else (low & 0xffff) | (result << 16)
            elif ins.id == A.ARM_INS_MVN:
                result = ~result & _MASK
    elif ins.id == A.ARM_INS_LDR and len(args) == 2:
        mem = args[1]
        if (mem.type == A.ARM_OP_MEM and mem.mem.base == A.ARM_REG_SP
                and not mem.mem.index and not ins.writeback and mem.mem.disp % 4 == 0):
            result = stack.get(mem.mem.disp)
        elif mem.type == A.ARM_OP_MEM and mem.mem.base == A.ARM_REG_PC:
            result = literals.get(ins.address)
        elif (immutable_word is not None and mem.type == A.ARM_OP_MEM and not mem.mem.index
              and not ins.writeback and mem.mem.base in regs and not mem.subtracted):
            address = (regs[mem.mem.base] + mem.mem.disp) & _MASK
            result = immutable_word(address)
    elif ins.id in _BINARY and len(args) in (2, 3):
        # Two operands: Rd = Rd op Rm (Thumb's two-address form).
        left = regs.get(args[0].reg) if len(args) == 2 else _value(args[1], regs)
        right = _value(args[-1], regs)
        if left is not None and right is not None:
            result = _BINARY[ins.id](left, right)
    elif ins.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW):
        if len(args) in (2, 3):
            left = _value(args[-2], regs)
            right = _value(args[-1], regs)
            if left is not None and right is not None:
                result = (left - right if ins.id in (A.ARM_INS_SUB, A.ARM_INS_SUBW)
                          else left + right) & _MASK
    written = set(ins.regs_access()[1])
    if ins.id in _MULTI_LOADS:
        destinations = args if ins.id == A.ARM_INS_POP else args[1:]
        written.update(op.reg for op in destinations)
    if ins.id == A.ARM_INS_LDRD:
        written.update(op.reg for op in args[:2])
    if ins.id in (A.ARM_INS_POP, A.ARM_INS_PUSH):
        written.add(A.ARM_REG_SP)
    if ins.writeback and ins.id in _MULTI_LOADS | _MULTI_STORES:
        written.add(args[0].reg)
    for reg in written:
        regs.pop(reg, None)
        if reg == A.ARM_REG_SP:
            stack.clear()
    if ins.writeback:
        for op in args:
            if op.type == A.ARM_OP_MEM:
                regs.pop(op.mem.base, None)
                if op.mem.base == A.ARM_REG_SP:
                    stack.clear()
    if result is not None and A.ARM_REG_R0 <= args[0].reg <= A.ARM_REG_R12:
        regs[args[0].reg] = result


def _meet(left, right):
    """Only equal facts on both incoming paths are guaranteed."""
    return {key: value for key, value in left.items() if right.get(key) == value}


def it_members(insns):
    members = set()
    remaining = 0
    last = None
    for pc, ins in insns.items():
        if pc != last:
            remaining = 0
        last = pc + ins.size
        if remaining:
            members.add(pc)
            remaining -= 1
        if ins.id == A.ARM_INS_IT:
            mask = ins.bytes[0] & 15
            if mask:
                remaining = 5 - (mask & -mask).bit_length()
    return members


# R9 is platform-specific and is deliberately excluded.
_CALL_PRESERVED = frozenset((A.ARM_REG_R4, A.ARM_REG_R5, A.ARM_REG_R6, A.ARM_REG_R7,
                             A.ARM_REG_R8, A.ARM_REG_R10, A.ARM_REG_R11))


def incoming_states(insns, roots, branches, in_it, tables, literals, immutable_word=None, *,
                     entry_binding=None, entry_stack=None, aapcs_calls=False, r9_preserved=False, transfer=_step):
    # A local branch target has modeled predecessors. Symbols, address-taken
    # entries and branches from outside this function can supply arbitrary state.
    states = {pc: ({}, {}) for pc in insns if pc in roots or any(src not in insns for src in branches.get(pc, ()))}
    if entry_binding is not None:
        entry, regs = entry_binding
        if entry not in states:
            raise ValueError("missing private function entry")
        states[entry] = dict(regs), dict(entry_stack or {})
    pending = deque(states)
    queued = set(states)

    def propagate(pc, regs, stack):
        if pc not in insns:
            return
        previous = states.get(pc)
        if previous is not None:
            regs, stack = _meet(previous[0], regs), _meet(previous[1], stack)
            if (regs, stack) == previous:
                return
        states[pc] = regs, stack
        if pc not in queued:
            pending.append(pc)
            queued.add(pc)

    while pending:
        pc = pending.popleft()
        queued.remove(pc)
        ins = insns[pc]
        regs, stack = states[pc]
        after = pc + ins.size
        if pc in tables:
            index, targets = tables[pc]
            for value, target in enumerate(targets):
                if index not in regs or regs[index] == value:
                    propagate(target, {**regs, index: value}, stack)
            continue
        if ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
            target = ins.operands[-1].imm & _MASK
            if ins.id in (A.ARM_INS_CBZ, A.ARM_INS_CBNZ) and pc not in in_it:
                reg = ins.operands[0].reg
                zero, nonzero = (after, target) if ins.id == A.ARM_INS_CBNZ else (target, after)
                if regs.get(reg, 0) == 0:
                    propagate(zero, {**regs, reg: 0}, stack)
                if regs.get(reg) != 0:
                    propagate(nonzero, regs, stack)
            else:
                propagate(target, regs, stack)
                if pc in in_it or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
                    propagate(after, regs, stack)
            continue
        if _return(ins):
            if pc in in_it:
                propagate(after, regs, stack)
            continue
        if ins.id == A.ARM_INS_IT:
            propagate(after, regs, stack)
            continue
        new_regs, new_stack = regs.copy(), stack.copy()
        if aapcs_calls and ins.id == A.ARM_INS_BL:
            new_regs = {r: v for r, v in new_regs.items()
                        if r in _CALL_PRESERVED or (r9_preserved and r == A.ARM_REG_R9)}
            new_stack.clear()
        else:
            transfer(ins, new_regs, new_stack, literals, immutable_word)
        if pc in in_it or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
            new_regs = _meet(regs, new_regs)
            new_stack = _meet(stack, new_stack)
        propagate(after, new_regs, new_stack)
    return states


def readonly_fields(image):
    objects = [(addr, addr + size) for rows in image.symbols.values()
               for addr, size, kind in rows if kind == "STT_OBJECT" and size >= 4]
    def read(address):
        if address % 4 or not any(lo <= address and address + 4 <= hi for lo, hi in objects):
            return None
        owners = [s for s in image.loads if s["p_vaddr"] < address + 4 and address < s["p_vaddr"] + s["p_memsz"]]
        if len(owners) != 1:
            return None
        seg, = owners
        if (seg["p_flags"] & 2 or not seg["p_flags"] & 4 or seg["p_paddr"] != seg["p_vaddr"]
                or address < seg["p_vaddr"] or address + 4 > seg["p_vaddr"] + seg["p_filesz"]
                or any(s["p_paddr"] != s["p_vaddr"] and s["p_paddr"] < address + 4
                       and address < s["p_paddr"] + s["p_filesz"] for s in image.loads)):
            return None
        return int.from_bytes(image.read(address, 4), "little")
    return read


def _scan(image, *, immutable_literals=False, immutable_fields=False, aapcs_calls=False, functions=None,
          referenced_indirect_targets=False):
    if functions is None:
        functions = list(iter_thumb_functions(image))
    points, maps, branches = _entry_points(image, functions, global_arguments=True,
                                           immutable_literals=immutable_literals, immutable_fields=immutable_fields,
                                           referenced_indirect_targets=referenced_indirect_targets,
                                           aapcs_calls=aapcs_calls)
    starts = sorted(maps)
    evidence, shapes = {}, {}
    immutable_word = readonly_fields(image) if immutable_fields else None
    for entry, length, insns in functions:
        calls = [(pc, ins) for pc, ins in insns.items() if ins.id == A.ARM_INS_BL or _is_tail(ins, insns)]
        if not calls:
            continue
        in_it = it_members(insns)
        tables = call_jump_tables(image, insns, points, branches, maps, starts, in_it) if immutable_literals else {}
        valid = (thumb_region_complete(entry, length, insns, maps, starts)
                 and not any(pc not in tables and computed_jump(ins) for pc, ins in insns.items()))
        states = (incoming_states(insns, points, branches, in_it, tables,
                                   literal_words(image, insns, maps, starts) if immutable_literals else {},
                                   immutable_word, aapcs_calls=aapcs_calls) if valid else {})
        for pc, ins in calls:
            values = {}
            if pc in states and pc not in in_it and ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID):
                regs, stack = states[pc]
                for i in range(4):
                    if A.ARM_REG_R0 + i in regs:
                        values[f"r{i}"] = regs[A.ARM_REG_R0 + i]
                values.update({f"[sp+{k}]": v for k, v in stack.items() if k >= 0})
            if pc in evidence:  # overlapping function symbols must agree
                values = _meet(evidence[pc], values)
            # Debug information can only withhold a fact it contradicts.
            evidence[pc] = _call_value_guard(image, pc, ins.size, values)
            # Only a complete four-byte transfer can later become a private
            # redirect without invalidating the original argument analysis.
            if ins.size == 4:
                shapes[pc] = ins.id
    return evidence, shapes


def call_arguments(image, pc, *, immutable_literals=False, immutable_fields=False, aapcs_calls=False, functions=None,
                   referenced_indirect_targets=False):
    """Return known unsigned register and outgoing stack words before a transfer.

    With ``aapcs_calls`` (every direct call follows the ordinary AAPCS), the
    callee-saved registers R4-R8, R10 and R11 keep their known values across an
    earlier BL in the caller, for example a constant hoisted out of a loop that
    also makes calls. Argument registers, R12, LR and every stack word are
    still forgotten there: a callee may overwrite its own stacked arguments.

    With ``referenced_indirect_targets`` and ``immutable_literals`` (every
    indirect call or jump lands on a referenced instruction start, see
    ``caller_entries``), an unresolved register transfer such as a timer
    callback no longer makes every instruction an entry with unknown facts.

    Mutable images supply an append-only journal of edited (start, end) spans in
    ``edits``. An edit invalidates cached arguments unless an optional
    ``preserves_call_arguments(span, transfer_shapes)`` predicate proves that
    the edit preserves them. transfer_shapes maps four-byte transfer PCs to
    their Capstone instruction IDs before the edit.
    """
    if immutable_fields and not immutable_literals:
        raise ValueError("object-field folding requires immutable flash")
    policy = immutable_literals, immutable_fields, aapcs_calls, referenced_indirect_targets
    cached = getattr(image, "_service_caller_facts", None)
    edits = getattr(image, "edits", ())
    preserves = getattr(image, "preserves_call_arguments", None)
    if (cached is None or cached[3] != policy or len(edits) < cached[0]
            or not all(preserves and preserves(span, cached[2]) for span in edits[cached[0]:])):
        evidence, shapes = _scan(image, immutable_literals=immutable_literals, immutable_fields=immutable_fields,
                                 aapcs_calls=aapcs_calls, functions=functions,
                                 referenced_indirect_targets=referenced_indirect_targets)
    else:
        _, evidence, shapes, _ = cached
    image._service_caller_facts = len(edits), evidence, shapes, policy
    return evidence.get(pc, {})
