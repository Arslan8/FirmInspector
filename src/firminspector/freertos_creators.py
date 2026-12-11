"""Recover the dynamic task creator from a verified FreeRTOS static constructor.

The two entry points must agree on initializer and ready-list targets, argument
roles, and the TCB field holding a stack. The dynamic constructor must obtain
the TCB and stack from two independently null-checked calls to one allocator.
"""
from collections import Counter
from dataclasses import dataclass
from struct import unpack_from

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A

from .call_context import ArgValue, _Flash, StackValue, _formal_states, _word
from .linked.freertos.discovery.cfg import instruction_edges
from .linked.freertos.caller_facts import _return
from .thumb_sites import candidate_sites, decode_function


DYNAMIC_ABI = "freertos_dynamic_task_constructor"
_MAX_BODY = 512


@dataclass(frozen=True)
class Allocation:
    site: int


@dataclass(frozen=True)
class StackBytes:
    """Four stack bytes per incoming element, as specified by the Cortex-M port."""


def _body(image, decoder, start):
    body, _, unresolved = decode_function(image, decoder, start, limit=_MAX_BODY)
    if not body or unresolved:
        return {}
    for ins in body.values():
        for dst in instruction_edges(ins, (), {}):
            if dst not in body and not (dst is None and _return(ins)):
                return {}
    return body


def _can_reach(body, start, target, avoid=None):
    seen = set()
    pending = [start]
    while pending:
        pc = pending.pop()
        if pc in seen or pc == avoid or pc not in body:
            continue
        if pc == target:
            return True
        seen.add(pc)
        pending.extend(instruction_edges(body[pc], (), {}))
    return False


def _calls(body):
    return {pc: ins.operands[0].imm & 0xffffffff for pc, ins in body.items() if ins.id == A.ARM_INS_BL}


def _stores(body, states, src, base):
    """Explicit word copies into a known structure field, with no indexed addressing."""
    for pc, ins in body.items():
        if ins.id != A.ARM_INS_STR or ins.writeback or len(ins.operands) != 2:
            continue
        reg, op = ins.operands
        state = states.get(pc, {})
        if (op.type == A.ARM_OP_MEM and not op.mem.index and op.mem.disp >= 0 and not op.mem.disp % 4
                and state.get(reg.reg) == src and state.get(op.mem.base) == base):
            yield pc, op.mem.disp


def _same_task_args(state):
    return all(_word(state, i) == ArgValue(i) for i in range(5))


def _tcb_write(ins, before, obj):
    return (ins.id in (A.ARM_INS_STR, A.ARM_INS_STRB, A.ARM_INS_STRH)
            and ins.operands[-1].type == A.ARM_OP_MEM
            and before.get(ins.operands[-1].mem.base) == obj)


def _retain_frame(before, after):
    after.update((k, v) for k, v in before.items() if isinstance(k, tuple) and k[0] == "stack")


def _anchor(image, flash, decoder, start):
    body = _body(image, decoder, start)
    if not body:
        return None
    calls = _calls(body)
    def static_tcb(ins, before, after):
        # A caller-provided StaticTask_t occupies storage distinct from the
        # current constructor's AAPCS frame.
        if _tcb_write(ins, before, ArgValue(6)):
            _retain_frame(before, after)
    states = _formal_states(image, flash, start, body, static_tcb)
    matches = set()
    for pc, init in calls.items():
        state = states.get(pc, {})
        # On this ABI the static constructor passes a local output slot, plus
        # the TCB supplied by its own caller, to the common initializer.
        output = _word(state, 5)
        if not (_same_task_args(state) and isinstance(output, StackValue) and output.offset < 0
                and _word(state, 6) == ArgValue(6)):
            continue
        for other, ready in calls.items():
            if init == ready or _word(states.get(other, {}), 0) != ArgValue(6):
                continue
            if _can_reach(body, start, other, avoid=pc):
                continue
            for store, offset in _stores(body, states, ArgValue(5), ArgValue(6)):
                if not _can_reach(body, start, pc, avoid=store):
                    matches.add((init, ready, offset))
    return matches.pop() if len(matches) == 1 else None


def _guarded(body, states, start, dest, handle):
    for pc, ins in body.items():
        if ins.id not in (A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
            continue
        reg, target = ins.operands
        if states.get(pc, {}).get(reg.reg) != handle:
            continue
        zero = target.imm & 0xffffffff if ins.id == A.ARM_INS_CBZ else pc + ins.size
        if not _can_reach(body, zero, dest) and not _can_reach(body, start, dest, avoid=pc):
            return True
    return False


def _dynamic(image, flash, decoder, start, anchor):
    init, ready, offset = anchor
    body = _body(image, decoder, start)
    if not body:
        return None
    calls = _calls(body)
    counts = Counter(calls.values())
    if counts[init] != 1 or counts[ready] != 1:
        return None
    init_site, = [pc for pc in calls if calls[pc] == init]
    ready_site, = [pc for pc in calls if calls[pc] == ready]
    if _can_reach(body, start, ready_site, avoid=init_site):
        return None
    allocators = [dst for dst, n in counts.items() if n == 2 and dst not in (init, ready)]
    if len(allocators) != 1:
        return None
    alloc, = allocators

    def track_alloc(ins, before, after):
        if calls.get(ins.address) == alloc:
            # An allocator is passed a byte count and owns the storage it returns.
            # Incoming stacked ABI parameters remain in its caller's frame.
            _retain_frame(before, after)
            after[A.ARM_REG_R0] = Allocation(ins.address)
        elif any(_tcb_write(ins, before, Allocation(pc)) for pc, callee in calls.items() if callee == alloc):
            _retain_frame(before, after)
        if ins.id == A.ARM_INS_LSL and len(ins.operands) == 3:
            dst, src, shift = ins.operands
            if (shift.type == A.ARM_OP_IMM and shift.imm == 2 and before.get(src.reg) == ArgValue(2)):
                after[dst.reg] = StackBytes()

    states = _formal_states(image, flash, start, body, track_alloc)
    state = states.get(init_site, {})
    if not _same_task_args(state) or _word(state, 5) != ArgValue(5):
        return None
    tcb = _word(state, 6)
    if not isinstance(tcb, Allocation) or _word(states.get(ready_site, {}), 0) != tcb:
        return None
    tcb_size = _word(states[tcb.site], 0)
    other, = [pc for pc, target in calls.items() if target == alloc and pc != tcb.site]
    stack = Allocation(other)
    if not (isinstance(tcb_size, int) and tcb_size >= offset + 4 and tcb_size % 4 == 0
            and isinstance(_word(states[stack.site], 0), StackBytes)):
        return None
    if not all(_guarded(body, states, start, init_site, obj) for obj in (tcb, stack)):
        return None
    if not any(disp == offset and not _can_reach(body, start, init_site, avoid=store)
               for store, disp in _stores(body, states, stack, tcb)):
        return None
    return dict(entry=start, initializer=init, ready_list=ready, allocator=alloc,
                tcb_bytes=tcb_size, tcb_stack_offset=offset)


def dynamic_creator(image):
    static = [pc for pc, name in image.functions.items() if name == "xTaskCreateStatic"]
    if len(static) != 1 or "xTaskCreate" in image.functions.values():
        return None
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    flash = _Flash(image)
    anchor = _anchor(image, flash, decoder, static[0])
    if not anchor:
        return None
    candidates = set()
    for site in candidate_sites(image, {anchor[0]}):
        region = image.region(site)
        # Both Thumb PUSH encodings that save LR. Validation follows from each
        # possible entry through all decoded branches and checks actual argument flow.
        for start in range(max(region.address, site - _MAX_BODY), site, 2):
            half, tail = unpack_from("<HH", region.data, start - region.address)
            if half & 0xff00 == 0xb500 or half == 0xe92d and tail & 0x4000:
                if start not in image.functions:
                    candidates.add(start)
    found = [row for start in sorted(candidates) if (row := _dynamic(image, flash, decoder, start, anchor))]
    if len(found) == 1:
        return dict(found[0], static_creator=static[0], method="shared_freertos_task_initialization")
    return None
