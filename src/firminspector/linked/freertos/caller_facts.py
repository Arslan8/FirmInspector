"""Local must-constants at ordinary linked Thumb call sites.

No profile values or callee signatures establish an argument. A forward CFG
analysis intersects incoming facts and starts external entries with no facts.
Computed intra-function transfers and incomplete decoding invalidate a function.
"""
from bisect import bisect_right
from collections import deque

from capstone import arm as A

from ..common.abi import _r9_is_callee_saved
from ..common.dwarf import guard_call_values
from ..common.thumb import is_single_pop_pc, iter_thumb_functions
from .caller_entries import entry_points as _entry_points
from .literals import direct_services_kernel, read_linked_data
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
# Catalog train 2 (``refined``, the six direct-services kernels only) also
# models these register-only instructions.
_REFINED_REG_ONLY = _REG_ONLY | {getattr(A, "ARM_INS_" + name) for name in
                                 "CLZ RBIT REV REV16 REVSH MLA SDIV UDIV BFI BFC SBFX SMULL UMLAL SMLAL ORN "
                                 "UXTAB UXTAH SXTAB SXTAH".split()}
_MULTI_LOADS = {A.ARM_INS_POP, A.ARM_INS_LDM, A.ARM_INS_LDMDB}
_MULTI_STORES = {A.ARM_INS_PUSH, A.ARM_INS_STM, A.ARM_INS_STMDB}
_MODELED = _REG_ONLY | _STORES | _MULTI_LOADS | _MULTI_STORES | {A.ARM_INS_LDRD, A.ARM_INS_STRD}
_REFINED_MODELED = _MODELED | _REFINED_REG_ONLY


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


# Writes to an interrupt mask, CPSID/CPSIE and barriers change no core
# register, no memory and not SP: an exception they let in restores all three.
_MASK_SYSREGS = frozenset(getattr(A, "ARM_SYSREG_" + name) for name in
                          ("PRIMASK", "BASEPRI", "BASEPRI_MAX", "FAULTMASK") if hasattr(A, "ARM_SYSREG_" + name))
_NO_EFFECT = frozenset(getattr(A, "ARM_INS_" + name) for name in ("CPS", "ISB", "DSB", "DMB")
                       if hasattr(A, "ARM_INS_" + name))


def _no_effect(ins):
    if ins.id in _NO_EFFECT:
        return True
    return (ins.id == A.ARM_INS_MSR and len(ins.operands) == 2 and ins.operands[0].type == A.ARM_OP_SYSREG
            and ins.operands[0].reg in _MASK_SYSREGS)


def _step(ins, regs, stack, literals, immutable_word=None, refined=False):
    """Apply ``ins`` to the register and outgoing-stack facts.

    The default is catalog train 1's transfer, which FreeRTOS images and
    images with no kernel keep (``literals.direct_services_kernel``).
    ``refined`` adds catalog train 2's rules for the six direct-services
    kernels: interrupt-mask writes, CPS and barriers change nothing, more
    register-only instructions are modelled, and STRD/LDRD move two SP slots.
    """
    if refined and _no_effect(ins):
        return
    if ins.id not in (_REFINED_MODELED if refined else _MODELED):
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
    elif refined and ins.id == A.ARM_INS_STRD and _sp_doubleword(args, ins) is not None:
        # STRD Rt, Rt2, [sp, #imm]: two outgoing words, as GCC stores an
        # 8-byte argument (Zephyr's k_timeout_t) on the stack.
        slot = _sp_doubleword(args, ins)
        for offset, op in ((0, args[0]), (4, args[1])):
            value = _value(op, regs)
            if value is None:
                stack.pop(slot + offset, None)
            else:
                stack[slot + offset] = value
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
    loaded = {}
    if refined and ins.id == A.ARM_INS_LDRD and _sp_doubleword(args, ins) is not None:
        slot = _sp_doubleword(args, ins)
        loaded = {op.reg: stack.get(slot + offset) for offset, op in ((0, args[0]), (4, args[1]))}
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
    for reg, value in loaded.items():
        if value is not None and A.ARM_REG_R0 <= reg <= A.ARM_REG_R12:
            regs[reg] = value


def _refined_step(ins, regs, stack, literals, immutable_word=None):
    """``_step`` with catalog train 2's rules, for the six direct-services kernels."""
    _step(ins, regs, stack, literals, immutable_word, refined=True)


def _sp_doubleword(args, ins):
    """The SP offset of an LDRD/STRD ``Rt, Rt2, [sp, #imm]`` without writeback or index, or None."""
    if len(args) != 3 or args[2].type != A.ARM_OP_MEM or ins.writeback:
        return None
    mem = args[2].mem
    if mem.base != A.ARM_REG_SP or mem.index or mem.disp % 4 or args[2].subtracted:
        return None
    return mem.disp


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
                     entry_binding=None, entry_stack=None, aapcs_calls=False, r9_preserved=False, transfer=_step,
                     call_clobbers=None):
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
            kept = _SCRATCH - call_clobbers(ins.operands[-1].imm & _MASK) if call_clobbers else ()
            if kept and any(r in kept for r in new_regs):
                call_clobbers.relied.add(pc)
            new_regs = {r: v for r, v in new_regs.items()
                        if r in _CALL_PRESERVED or (r9_preserved and r == A.ARM_REG_R9) or r in kept}
            new_stack.clear()
        else:
            transfer(ins, new_regs, new_stack, literals, immutable_word)
        if pc in in_it or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID):
            new_regs = _meet(regs, new_regs)
            new_stack = _meet(stack, new_stack)
        propagate(after, new_regs, new_stack)
    return states


_SCRATCH = frozenset((A.ARM_REG_R0, A.ARM_REG_R1, A.ARM_REG_R2, A.ARM_REG_R3, A.ARM_REG_R12))


# Instructions whose exception handler may write the stacked R0-R3 and R12.
_TRAPS = frozenset((A.ARM_INS_SVC, A.ARM_INS_BKPT, A.ARM_INS_UDF))


class CallClobbers:
    """Which of R0-R3 and R12 a direct call may write, from the callee's whole body and its callees.

    GCC's -fipa-ra keeps a value in R2 across a call to a static helper that
    never writes R2 (``movs r2, #0; bl check; mov r1, r2``). A callee is
    summarized only when its symbol's range decodes completely and every
    way out of it is a return, a direct call or a direct tail branch to
    another summarized function. Then the registers its instructions write,
    with those of its callees, are the only ones the call can change: an
    exception preserves them, and AAPCS returns to the instruction after the
    call. A trap writes R0-R3 and R12: an ``SVC`` handler may change the
    stacked frame, a semihosting ``BKPT`` returns its result in R0 (Zephyr's
    and picolibc's ``bkpt 0xab; bx lr``), and a handler may emulate a
    ``UDF``. Anything else, a recursive cycle included, may write all five.

    The call must also return exactly once, through its own frame
    (``_returns_once``): ``setjmp`` returns a second time from ``longjmp``,
    and a context switch (``str sp, [r1]; ldr sp, [r0]; pop {..., pc}``)
    resumes the call on another thread's registers. Either way the scratch
    registers at the return are whatever the other path left there.
    """

    def __init__(self, functions, maps, starts):
        self.functions = {entry: (length, insns) for entry, length, insns in functions}
        self.maps, self.starts = maps, starts
        self.cache = {}
        self.callees = {}       # summarized entry -> {transfer pc: target} of the calls and tail branches in it
        self.relied = set()     # call sites where a scratch register's fact survived on a summary

    def dependent_transfers(self):
        """Every call site that kept a scratch fact, and every transfer in the bodies its summary read.

        Such a fact depends on those bodies. Redirecting any of these
        transfers (to a specialized copy that may write the register) must
        invalidate the cached arguments, so ``_scan`` withholds their shapes.
        """
        found, pending, seen = set(self.relied), [], set()
        for functions in self.functions.values():
            for pc in self.relied & functions[1].keys():
                pending.append(functions[1][pc].operands[-1].imm & _MASK)
        while pending:
            entry = pending.pop()
            if entry in seen:
                continue
            seen.add(entry)
            for pc, target in self.callees.get(entry, {}).items():
                found.add(pc)
                pending.append(target)
        return found

    def __call__(self, target):
        if target in self.cache:
            return self.cache[target]
        self.cache[target] = _SCRATCH   # in progress: a cycle writes everything
        result = self._summary(target)
        self.cache[target] = result
        return result

    def _summary(self, entry):
        found = self.functions.get(entry)
        if found is None:
            return _SCRATCH
        length, insns = found
        if entry not in insns or not thumb_region_complete(entry, length, insns, self.maps, self.starts):
            return _SCRATCH
        in_it = it_members(insns)
        written, seen, pending = set(), set(), [entry]
        callees = self.callees.setdefault(entry, {})
        while pending:
            pc = pending.pop()
            if pc in seen:
                continue
            seen.add(pc)
            ins = insns.get(pc)
            if ins is None:
                return _SCRATCH   # falls or branches past the decoded body
            if ins.id in _TRAPS or ins.id == A.ARM_INS_BLX or computed_jump(ins):
                return _SCRATCH
            written |= _written_registers(ins) & _SCRATCH
            unconditional = ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID) and pc not in in_it
            if ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ, A.ARM_INS_BL):
                target = ins.operands[-1].imm & _MASK
                if ins.id == A.ARM_INS_BL or target not in insns:
                    callees[pc] = target
                    written |= self(target)   # a call, or a tail branch to another function
                else:
                    pending.append(target)
                if ins.id == A.ARM_INS_B and unconditional:
                    continue
            elif _return(ins) and unconditional:
                continue
            pending.append(pc + ins.size)
            if written == _SCRATCH:
                return _SCRATCH
        if not _returns_once(entry, insns, in_it):
            return _SCRATCH
        return frozenset(written)


# Instructions whose Capstone write set (``regs_access``) is complete for core
# registers apart from base writeback, which ``_written_registers`` adds. For
# anything else every register operand counts as written: Capstone 5 reports
# no write for ``stmdb r0!, {...}``'s base or for MRC/MRRC's destinations.
_WRITES_REPORTED = _REFINED_MODELED | _NO_EFFECT | {getattr(A, "ARM_INS_" + name) for name in (
    "B", "BL", "BX", "CBZ", "CBNZ", "TBB", "TBH", "IT", "MSR", "MRS", "VMRS",
    "LDREX", "LDREXB", "LDREXH", "STREX", "STREXB", "STREXH") if hasattr(A, "ARM_INS_" + name)}


def _written_registers(ins):
    """Every core register ``ins`` may write, over-approximating what Capstone reports."""
    ops = ins.operands
    regs = set(ins.regs_access()[1])
    if ins.id in _MULTI_LOADS:
        regs.update(op.reg for op in (ops if ins.id == A.ARM_INS_POP else ops[1:]))
    if ins.id == A.ARM_INS_LDRD:
        regs.update(op.reg for op in ops[:2])
    if ins.writeback:
        bases = {op.mem.base for op in ops if op.type == A.ARM_OP_MEM}
        if not bases and ops and ops[0].type == A.ARM_OP_REG:
            bases = {ops[0].reg}     # LDM/STM/VLDM/VSTM Rn!, {...}
        regs |= bases
    if ins.id not in _WRITES_REPORTED:
        regs.update(op.reg for op in ops if op.type == A.ARM_OP_REG)
    return regs


class _Escape(Exception):
    """The body may return more than once or through another frame."""


_SP, _LR, _PC = A.ARM_REG_SP, A.ARM_REG_LR, A.ARM_REG_PC
_STACK_SYSREGS = frozenset(getattr(A, "ARM_SYSREG_" + name) for name in ("MSP", "PSP", "MSP_NS", "PSP_NS")
                           if hasattr(A, "ARM_SYSREG_" + name))
_LOADS = {A.ARM_INS_LDR, A.ARM_INS_LDRB, A.ARM_INS_LDRH, A.ARM_INS_LDRSB, A.ARM_INS_LDRSH}
_ALL_STORES = _STORES | {A.ARM_INS_STRD} | _MULTI_STORES
_ALL_LOADS = _LOADS | {A.ARM_INS_LDRD} | _MULTI_LOADS
_ADD_SUB = {A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW}
_WIDEN = 8          # more frame offsets than this for one register: any offset
_FRAME_STEPS = 20000


def _returns_once(entry, insns, in_it):
    """Whether every return of this body goes once to its caller, through the caller's own frame.

    A forward analysis over the body tracks SP as an offset from the entry
    SP, which registers hold a frame address (an offset, or unknown) and
    which registers and stack slots hold the return address. It refuses:

    - a write to SP other than PUSH/POP, an immediate ADD/SUB, writeback by
      an immediate, or a copy of a known frame address (the ``-O0`` frame
      pointer's ``mov sp, r7``); MSR to MSP, PSP or CONTROL; MRS of MSP or
      PSP;
    - the return address leaving the frame: stored outside a known slot of
      it, passed to a call, or used by anything but a copy, a store to the
      frame or the return (``setjmp``'s ``stmia r0!, {..., lr}``);
    - a frame address at or above the lowest saved register (or the entry SP
      when nothing is pushed) leaving a register: stored, passed to a call,
      held at a return or tail branch (``str sp, [r1]``);
    - a return or tail branch with SP away from its entry value or a return
      address not proven to be the incoming one.

    Addresses of locals, below every saved register, may be stored and
    passed: under C object bounds they reach only their own object, the
    assumption FirmBOLT's FrameSlots also makes.
    """
    state = {"sp": 0, "floor": 0, "frame": {}, "ret": {_LR: True}, "slots": {}}
    states, pending, steps = {entry: state}, [entry], 0
    try:
        while pending:
            pc = pending.pop()
            steps += 1
            if steps > _FRAME_STEPS:
                return False
            state, ins = states[pc], insns.get(pc)
            if ins is None:
                return False
            conditional = pc in in_it or ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID)
            successors = []
            if ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
                target = ins.operands[-1].imm & _MASK
                if target in insns:
                    successors.append((target, state))
                else:
                    _leave(state)     # a tail branch: the callee returns to our caller
                if ins.id != A.ARM_INS_B or conditional:
                    successors.append((pc + ins.size, state))
            elif _return(ins):
                if ins.id == A.ARM_INS_BX:
                    after = state
                    proven = state["ret"].get(_LR) is True
                else:
                    after = _frame_step(ins, state)
                    slot = state["sp"] + (4 * (len(ins.operands) - 1) if ins.id == A.ARM_INS_POP else 0)
                    proven = state["slots"].get(slot) is True
                if not proven or after["sp"] != 0:
                    raise _Escape
                _check_arguments(after)
                if conditional:
                    successors.append((pc + ins.size, state))
            else:
                after = _frame_step(ins, state)
                successors.append((pc + ins.size, _frame_meet(state, after) if conditional else after))
            for target, incoming in successors:
                if target not in insns:
                    return False
                old = states.get(target)
                merged = incoming if old is None else _frame_meet(old, incoming)
                if merged != old:
                    states[target] = merged
                    pending.append(target)
    except _Escape:
        return False
    return True


def _leave(state):
    """A tail branch: the caller's frame and return address, untouched, go to the next callee."""
    if state["ret"].get(_LR) is not True or state["sp"] != 0:
        raise _Escape
    _check_arguments(state)


def _check_arguments(state):
    """At a call, tail branch or return: no scratch register carries the return address or a saved-area address.

    R4-R11 need no check: under ``aapcs_calls`` a callee does not read
    them, and the ``-O0`` frame pointer R7 stays in one across calls.
    """
    for reg in _SCRATCH:
        if _exposes(state, reg) or reg in state["ret"]:
            raise _Escape


def _frame_meet(left, right):
    if left["sp"] != right["sp"]:
        raise _Escape
    frame = {}
    for reg in left["frame"].keys() | right["frame"].keys():
        a, b = left["frame"].get(reg), right["frame"].get(reg)
        offsets = (a[0] if a else frozenset()) | (b[0] if b else frozenset())
        if len(offsets) > _WIDEN:
            offsets = frozenset((None,))
        frame[reg] = offsets, bool(a and b and a[1] and b[1] and a[0] == b[0])
    def may(x, y):
        return {k: bool(x.get(k) and y.get(k)) for k in x.keys() | y.keys()}
    return {"sp": left["sp"], "floor": min(left["floor"], right["floor"]), "frame": frame,
            "ret": may(left["ret"], right["ret"]), "slots": may(left["slots"], right["slots"])}


def _offsets(state, reg):
    """The frame offsets ``reg`` may hold (None: an unknown one), or None when it holds no frame address."""
    if reg == _SP:
        return frozenset((state["sp"],))
    found = state["frame"].get(reg)
    return found[0] if found else None


def _exposes(state, reg):
    offsets = _offsets(state, reg)
    return offsets is not None and any(o is None or o >= state["floor"] for o in offsets)


def _known(state, reg):
    """The one frame offset ``reg`` certainly holds, or None."""
    if reg == _SP:
        return state["sp"]
    found = state["frame"].get(reg)
    if found and found[1] and len(found[0]) == 1:
        offset, = found[0]
        return offset
    return None


def _address(state, base, disp=0, index=0):
    """('frame', offset or None) for an access through a frame address, or ('other', None)."""
    if base == _SP or base in state["frame"]:
        known = _known(state, base)
        if known is None or index:
            return "frame", None
        return "frame", known + disp
    return "other", None


def _frame_step(ins, state):
    """The frame state after ``ins``; raises _Escape for anything ``_returns_once`` refuses."""
    ops, iid = ins.operands, ins.id
    if iid in _TRAPS or iid == A.ARM_INS_BLX or computed_jump(ins):
        raise _Escape
    if iid == A.ARM_INS_MSR and not _no_effect(ins):
        raise _Escape
    if (iid == A.ARM_INS_MRS and len(ops) == 2 and ops[1].type == A.ARM_OP_SYSREG
            and ops[1].reg in _STACK_SYSREGS):
        raise _Escape
    reads, written = (set(regs) for regs in ins.regs_access())
    # Capstone 5 omits some sources (USAT/SSAT's, UXTAB/SXTAB/PKHBT's second):
    # a register operand it does not report as written counts as read.
    reads |= {op.reg for op in ops if op.type == A.ARM_OP_REG} - written
    new = {"sp": state["sp"], "floor": state["floor"], "frame": dict(state["frame"]),
           "ret": dict(state["ret"]), "slots": dict(state["slots"])}
    results = {}            # register -> (frame status or None, return-address status or None)
    sp = None               # SP after the instruction, when it moves in a way the analysis follows

    def holds_return(regs):
        if any(reg in state["ret"] for reg in regs):
            raise _Escape

    def store(data, kind, offset, width):
        if _exposes(state, data):
            raise _Escape
        ret = state["ret"].get(data)
        if ret is not None and (kind != "frame" or offset is None or width != 4):
            raise _Escape
        if kind != "frame":
            return              # outside this frame: C object bounds keep it off the saved registers
        if offset is None:
            new["slots"] = dict.fromkeys(new["slots"], False)
            return
        for k in [k for k in new["slots"] if k < offset + width and offset < k + 4]:
            del new["slots"][k]
        if ret is not None:
            new["slots"][offset] = ret
            new["floor"] = min(new["floor"], offset)

    def load(dest, kind, offset, width):
        if dest == _SP:
            raise _Escape
        ret = None
        if kind == "frame" and width == 4:
            ret = (False if new["slots"] else None) if offset is None else state["slots"].get(offset)
        results[dest] = (None, ret)

    if iid == A.ARM_INS_BL:
        _check_arguments(state)
        for reg in _SCRATCH | {_LR}:
            new["frame"].pop(reg, None)
            new["ret"].pop(reg, None)
        return new
    if iid in (A.ARM_INS_VPUSH, A.ARM_INS_VPOP):
        size = sum(8 if ins.reg_name(op.reg).startswith("d") else 4 for op in ops)
        if iid == A.ARM_INS_VPUSH:
            new["sp"] = state["sp"] - size
            new["floor"] = min(new["floor"], new["sp"])
            for k in [k for k in new["slots"] if new["sp"] - 4 < k < state["sp"]]:
                del new["slots"][k]
        else:
            new["sp"] = state["sp"] + size
        return new
    multiple = iid in (A.ARM_INS_PUSH, A.ARM_INS_POP, A.ARM_INS_STM, A.ARM_INS_STMDB, A.ARM_INS_LDM,
                       A.ARM_INS_LDMDB)
    if multiple:
        storing = iid in _ALL_STORES
        base = _SP if iid in (A.ARM_INS_PUSH, A.ARM_INS_POP) else ops[0].reg
        regs = [op.reg for op in (ops if base == _SP and iid in (A.ARM_INS_PUSH, A.ARM_INS_POP) else ops[1:])]
        holds_return(reads - set(regs) if storing else reads)
        kind, start = _address(state, base)
        down = iid in (A.ARM_INS_PUSH, A.ARM_INS_STMDB, A.ARM_INS_LDMDB)
        if start is not None and down:
            start -= 4 * len(regs)
        for i, reg in enumerate(regs):
            (store if storing else load)(reg, kind, None if start is None else start + 4 * i, 4)
        if iid in (A.ARM_INS_PUSH, A.ARM_INS_POP) or ins.writeback:
            moved = None if start is None else (start if down else start + 4 * len(regs))
            if base == _SP:
                if moved is None:
                    raise _Escape
                sp = moved
                if storing:
                    new["floor"] = min(new["floor"], moved)
            elif storing or base not in regs:
                results[base] = (_moved_status(state, base, moved), None)
    elif iid in _ALL_STORES or iid in _ALL_LOADS:
        storing = iid in _ALL_STORES
        mem = next(op for op in ops if op.type == A.ARM_OP_MEM)
        regs = [op.reg for op in ops if op.type == A.ARM_OP_REG]
        holds_return(reads - set(regs) if storing else reads)
        post = ins.writeback and ops[-1].type != A.ARM_OP_MEM
        if mem.mem.base == _PC:
            kind, offset = "other", None
        else:
            kind, offset = _address(state, mem.mem.base, 0 if post else mem.mem.disp, mem.mem.index)
        width = 4 if iid in (A.ARM_INS_STR, A.ARM_INS_STRD, A.ARM_INS_LDR, A.ARM_INS_LDRD) else \
            2 if iid in (A.ARM_INS_STRH, A.ARM_INS_LDRH, A.ARM_INS_LDRSH) else 1
        for i, reg in enumerate(regs):
            (store if storing else load)(reg, kind, None if offset is None else offset + 4 * i, width)
        if ins.writeback:
            sp = _writeback(state, ins, mem, post, results)
            if storing and mem.mem.base == _SP and not post:
                new["floor"] = min(new["floor"], sp)
    elif (iid == A.ARM_INS_MOV and len(ops) == 2 and ops[1].type == A.ARM_OP_REG
          and ops[1].shift.type == A.ARM_SFT_INVALID):
        src, dst = ops[1].reg, ops[0].reg
        if dst == _SP:
            sp = _known(state, src)
            if sp is None:
                raise _Escape
        else:
            status = (frozenset((state["sp"],)), True) if src == _SP else state["frame"].get(src)
            results[dst] = (status, state["ret"].get(src))
    elif iid in _ADD_SUB and len(ops) in (2, 3) and ops[-1].type == A.ARM_OP_IMM:
        holds_return(reads)
        dst, src = ops[0].reg, ops[-2].reg
        delta = ops[-1].imm if iid in (A.ARM_INS_ADD, A.ARM_INS_ADDW) else -ops[-1].imm
        status = None
        if src == _SP or src in state["frame"]:
            offsets, definite = (frozenset((state["sp"],)), True) if src == _SP else state["frame"][src]
            status = frozenset(None if o is None else o + delta for o in offsets), definite
        if dst == _SP:
            if status is None or not status[1] or len(status[0]) != 1 or None in status[0]:
                raise _Escape
            sp, = status[0]
        else:
            results[dst] = (status, None)
    else:
        holds_return(reads)
        if _SP in written:
            raise _Escape
        derived = any(reg == _SP or reg in state["frame"] for reg in reads)
        for reg in written:
            results[reg] = ((frozenset((None,)), False) if derived else None, None)

    for reg in written:
        results.setdefault(reg, (None, None))
    for reg, (frame, ret) in results.items():
        new["frame"].pop(reg, None)
        new["ret"].pop(reg, None)
        if reg in (_SP, _PC):
            continue
        if frame is not None:
            new["frame"][reg] = frame
        if ret is not None:
            new["ret"][reg] = ret
    if sp is not None:
        new["sp"] = sp
    elif _SP in written:
        raise _Escape
    return new


def _moved_status(state, base, moved):
    """The frame status of a writeback base that moved to ``moved`` (None: an unknown offset)."""
    if base != _SP and base not in state["frame"]:
        return None
    return (frozenset((moved,)), True) if moved is not None else (frozenset((None,)), False)


def _writeback(state, ins, mem, post, results):
    """Apply an LDR/STR/LDRD/STRD base writeback; return the new SP, or None when the base is not SP."""
    base, last = mem.mem.base, ins.operands[-1]
    if mem.mem.index or (post and last.type != A.ARM_OP_IMM):
        if base == _SP:
            raise _Escape
        results[base] = (_moved_status(state, base, None), None)
        return None
    step = (-last.imm if last.subtracted else last.imm) if post else mem.mem.disp
    known = _known(state, base)
    moved = None if known is None else known + step
    if base == _SP:
        if moved is None:
            raise _Escape
        return moved
    results[base] = (_moved_status(state, base, moved), None)
    return None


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
    # R9 is callee-saved like R4-R8 when every object's build attributes say
    # so (Tag_ABI_PCS_R9_use = V6): GCC -O2 keeps a timeout's high word there.
    # Catalog train 2's call-word rules (R9 from the build attributes, scratch
    # registers across a summarized call, the refined transfer) apply to the
    # six direct-services kernels only; FreeRTOS images and images with no
    # kernel keep train 1's (``literals.direct_services_kernel``).
    refined = direct_services_kernel(image)
    r9_preserved = refined and aapcs_calls and _r9_is_callee_saved(image)
    clobbers = CallClobbers(functions, maps, starts) if refined and aapcs_calls else None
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
                                   immutable_word, aapcs_calls=aapcs_calls, r9_preserved=r9_preserved,
                                   call_clobbers=clobbers, transfer=_refined_step if refined else _step)
                  if valid else {})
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
    if clobbers is not None:
        # A scratch fact kept across a call depends on the callee's body: a
        # redirect of that call, or of a call inside the callee, can change it.
        for pc in clobbers.dependent_transfers():
            shapes.pop(pc, None)
    return evidence, shapes


def call_arguments(image, pc, *, immutable_literals=False, immutable_fields=False, aapcs_calls=False, functions=None,
                   referenced_indirect_targets=False):
    """Return known unsigned register and outgoing stack words before a transfer.

    With ``aapcs_calls`` (every direct call follows the ordinary AAPCS), the
    callee-saved registers R4-R8, R10 and R11 keep their known values across an
    earlier BL in the caller, for example a constant hoisted out of a loop that
    also makes calls; so does R9 when the build attributes make it callee-saved
    (Tag_ABI_PCS_R9_use absent or V6 in every object). R0-R3 and R12 keep
    their values across a direct call only when ``CallClobbers`` proves that
    the callee and everything it calls never write them and that the call
    returns once, through its own frame (GCC's -fipa-ra keeps a value in R2
    across a static helper that never writes R2). LR and every stack word are
    always forgotten there: a callee may overwrite its own stacked arguments.

    With ``referenced_indirect_targets`` and ``immutable_literals`` (every
    indirect call or jump lands on a referenced instruction start, see
    ``caller_entries``), an unresolved register transfer such as a timer
    callback no longer makes every instruction an entry with unknown facts.
    Only relocated words and immediates name code then: a number the link did
    not relocate is data even when it equals an instruction address. A
    difference of code addresses compared only with zero is an equality test,
    not address arithmetic, and a copy of the incoming LR is a return.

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
