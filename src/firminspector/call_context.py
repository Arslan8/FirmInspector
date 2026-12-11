"""Follow a formal argument back through the firmware's identified direct callers."""
from collections import defaultdict, deque
from functools import lru_cache

from capstone import arm as A
from .linked.freertos.caller_facts import it_members
from .linked.freertos.discovery.cfg import instruction_edges
from .linked.freertos.discovery.instances import ArgValue, StackValue, _ARGS, join_states, _store, transfer_state


# Number of stack argument bytes at ordinary calls in the validated Cortex-M
# FreeRTOS ABI. With an unknown prototype, a caller's stack facts are killed.
_STACK_BYTES = {
    "xTaskCreate": 8, "xTaskCreateStatic": 12,
    "xQueueGenericCreate": 0, "xQueueGenericCreateStatic": 4, "xQueueGenericSend": 0,
    "vQueueAddToRegistry": 0, "xQueueCreateMutex": 0, "pvPortMalloc": 0,
    "xQueueCreateCountingSemaphore": 0,
}


class _Flash:
    """Read-only mapped-memory interface of the shared Thumb interpreter."""
    def __init__(self, image):
        self.image = image
        self.readonly_ranges = [(r.address, r.end) for r in image.regions if not r.writable]

    def read(self, address, length):
        region = self.image.region(address, length)
        return region.data[address - region.address:address - region.address + length] if region else None


def _private_frame(insns):
    """Recognize frames that never pass, store, or otherwise materialize a local address."""
    frame = {A.ARM_REG_SP}
    for ins in insns.values():
        ops = ins.operands
        if (ins.id in (A.ARM_INS_MOV, A.ARM_INS_ADD, A.ARM_INS_ADDW)
                and len(ops) >= 2 and ops[0].reg in (A.ARM_REG_R7, A.ARM_REG_R11)
                and ops[1].type == A.ARM_OP_REG and ops[1].reg == A.ARM_REG_SP):
            frame.add(ops[0].reg)
    for ins in insns.values():
        ops = ins.operands
        if any(op.type == A.ARM_OP_MEM and op.mem.index in frame for op in ops):
            return False
        if not any(op.type == A.ARM_OP_REG and op.reg in frame for op in ops):
            continue
        if ins.id == A.ARM_INS_POP or ins.id == A.ARM_INS_PUSH and ins.address == min(insns):
            continue
        if (ins.id in (A.ARM_INS_MOV, A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW)
                and ops[0].reg in frame
                and all(op.type == A.ARM_OP_IMM or op.type == A.ARM_OP_REG and op.reg in frame for op in ops[1:])):
            continue
        return False
    return True


def _word(state, index):
    if index < len(_ARGS):
        return state.get(_ARGS[index])
    sp = state.get(A.ARM_REG_SP)
    if isinstance(sp, StackValue):
        return state.get(("stack", sp.offset + (index - len(_ARGS)) * 4))


def _formal_states(image, flash, start, body, extend=None):
    """Track forwarded AAPCS words and their frame-relative spills across CFG joins."""
    incoming = {reg: ArgValue(n) for n, reg in enumerate(_ARGS)}
    incoming[A.ARM_REG_SP] = StackValue(0)
    incoming.update({("stack", i * 4): ArgValue(i + 4) for i in range(7)})
    states = {start: incoming}
    todo = deque([start])
    private = _private_frame(body)
    conditional = it_members(dict(sorted(body.items())))
    table_edges = {pc: targets for pc, (_, targets) in image.switch_tables.items() if pc in body}
    while todo:
        pc = todo.popleft()
        ins, before = body[pc], states[pc]
        after = transfer_state(flash, ins, before, False)
        sp = before.get(A.ARM_REG_SP)
        if private and isinstance(sp, StackValue) and ins.id in (A.ARM_INS_STR, A.ARM_INS_STRH,
                                                              A.ARM_INS_STRB, A.ARM_INS_STRD):
            mem = ins.operands[-1]
            if mem.type == A.ARM_OP_MEM and not isinstance(before.get(mem.mem.base), StackValue):
                # No register that the function stored/passed can alias its own private frame.
                # The shared transfer kills unknown memory conservatively; restore these locals.
                for key, val in before.items():
                    if isinstance(key, tuple) and key[0] == "stack" and sp.offset <= key[1] < 0:
                        after[key] = val
        if ins.id == A.ARM_INS_LDRD and not ins.writeback:
            a, b, src = ins.operands
            base = before.get(src.mem.base) if src.type == A.ARM_OP_MEM and not src.mem.index else None
            if isinstance(base, StackValue):
                for i, dst in enumerate((a, b)):
                    value = before.get(("stack", base.offset + src.mem.disp + 4*i))
                    if value is not None:
                        after[dst.reg] = value
        if ins.id == A.ARM_INS_STRD and not ins.writeback:
            a, b, dest = ins.operands
            base = before.get(dest.mem.base) if dest.type == A.ARM_OP_MEM and not dest.mem.index else None
            if isinstance(base, StackValue):
                # A store with a known frame address only affects the overlapped bytes.
                after.update((k, v) for k, v in before.items() if isinstance(k, tuple))
                for i, src in enumerate((a, b)):
                    slot = ("stack", base.offset + dest.mem.disp + 4*i)
                    _store(after, slot, before.get(src.reg))
        if private and ins.id == A.ARM_INS_BL:
            # Only the declared outgoing arguments are visible to this callee.
            nbytes = _STACK_BYTES.get(image.functions.get(ins.operands[0].imm & 0xffffffff))
            if nbytes is not None and isinstance(sp, StackValue):
                for key, val in before.items():
                    if isinstance(key, tuple) and key[0] == "stack" and sp.offset + nbytes <= key[1] < 0:
                        after[key] = val
        if ins.id in (A.ARM_INS_BL, A.ARM_INS_BLX) and not image.r9_preserved:
            after.pop(A.ARM_REG_R9, None)
        if extend is not None:
            extend(ins, before, after)
        if pc in conditional:
            after = join_states(before, after)
        if pc in table_edges:
            # TBB/TBH only read their index and table before transferring control.
            after = before
        for target in instruction_edges(ins, (), table_edges):
            if target not in body:
                continue
            merged = after if target not in states else join_states(states[target], after)
            if states.get(target) != merged:
                states[target] = merged
                todo.append(target)
    return states


def recover_forwarded(image, rows, requested, visited, explored, decode, scan):
    """Enrich missing site words only when all identified direct caller contexts agree.

    Evidence records the contributing call instructions. Roots, known address-taken
    wrappers, recursion and unresolved call contexts cannot establish a new value.
    """
    flash = _Flash(image)

    @lru_cache(None)
    def states(owner):
        body, _, unresolved = decode(owner)
        if not body or unresolved:
            return {}
        raw = _formal_states(image, flash, owner, body)
        return {pc: (body[pc].operands[0].imm & 0xffffffff, state)
                for pc, state in raw.items() if body[pc].id in (A.ARM_INS_B, A.ARM_INS_BL)}

    @lru_cache(None)
    def address_taken(owner):
        pointer = (owner | 1).to_bytes(4, "little")
        return owner in image.boot_roots or any(pointer in r.data for r in image.regions)

    incoming = None
    def resolve(owner, arg, ancestors):
        nonlocal incoming
        if owner in ancestors or len(ancestors) >= 8 or address_taken(owner):
            return None
        if incoming is None:
            incoming = defaultdict(list)
            # Check even unverified encodings: an undecodable potential caller
            # makes the result ambiguous instead of silently increasing precision.
            for pc, dst in scan(image, image.functions.keys() | explored).items():
                incoming[dst].append(pc)
        values = set()
        evidence = set()
        for pc in incoming.get(owner, ()):
            caller = image.owner(pc)
            if caller is None:
                caller = visited.get(pc)
            if caller is None:
                return None
            transfer = states(caller).get(pc)
            if transfer is None or transfer[0] != owner:
                return None
            value = _word(transfer[1], arg.index)
            if isinstance(value, ArgValue):
                resolved = resolve(caller, value, (*ancestors, owner))
                if resolved is None:
                    return None
                value, outer = resolved
                evidence.update(outer)
            if not isinstance(value, int):
                return None
            values.add(value)
            evidence.add(pc)
            if len(values) != 1:
                return None
        if values:
            return values.pop(), sorted(evidence)

    for site, owner, dst, words, scope, _ in rows:
        unknown = [i for i in requested.get(dst, ()) if words[i] is None]
        if not unknown:
            continue
        transfer = states(owner).get(site)
        if transfer is None or transfer[0] != dst:
            continue
        at_site = transfer[1]
        for i in unknown:
            formal = _word(at_site, i)
            if isinstance(formal, ArgValue):
                resolved = resolve(owner, formal, ())
                if resolved is not None:
                    words[i], scope[i] = resolved
