# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PSecLab. Adapted from FastDyn.
"""Static FreeRTOS creation/use sites and Thumb argument flow.

Facts describe a code location, never the number of dynamic allocations or a
scheduler invariant. Locally forwarded handles and global storage addresses
are reported separately; a load from mutable storage has no proven pointee.
"""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from functools import lru_cache, reduce

from capstone import CS_AC_WRITE
from capstone import arm as A

from .image import thumb_decoder
from .cfg import (decode_function, direct_target, jump_tables, predicated, reachable,
                       resolve_function, resolve_veneer, semihosting_call)


_TASK_CREATE = {"xTaskCreate", "xTaskCreateStatic", "xTaskCreateAffinitySet",
                "xTaskCreateStaticAffinitySet"}
_OBJECT_CREATE = {
    "xQueueGenericCreate": "queue", "xQueueGenericCreateStatic": "queue",
    "xQueueCreate": "queue", "xQueueCreateStatic": "queue",
    "xQueueCreateSet": "queue_set", "xQueueCreateSetStatic": "queue_set",
    "xQueueCreateMutex": "mutex", "xQueueCreateMutexStatic": "mutex",
    "xSemaphoreCreateMutex": "mutex", "xSemaphoreCreateRecursiveMutex": "mutex",
    "xQueueCreateCountingSemaphore": "semaphore", "xQueueCreateCountingSemaphoreStatic": "semaphore",
    "xSemaphoreCreateBinary": "semaphore", "xSemaphoreCreateCounting": "semaphore",
    "xTimerCreate": "timer", "xTimerCreateStatic": "timer",
    "xEventGroupCreate": "event_group", "xEventGroupCreateStatic": "event_group",
    "xStreamBufferGenericCreate": "stream_buffer_family",
    "xStreamBufferGenericCreateStatic": "stream_buffer_family",
}
_USES = {"xQueueReceive", "xQueuePeek", "xQueueGenericSend", "xQueueSend",
         "xSemaphoreTake", "xQueueSemaphoreTake", "xQueueTakeMutexRecursive",
         "xQueueGiveMutexRecursive", "xTimerGenericCommand", "xTimerGenericCommandFromTask",
         "xEventGroupWaitBits", "xEventGroupSetBits", "xEventGroupClearBits",
         "xQueueGenericSendFromISR", "xQueueGiveFromISR", "xQueueReceiveFromISR", "xQueuePeekFromISR",
         "xQueueSelectFromSet", "xQueueSelectFromSetFromISR",
         "xEventGroupSetBitsFromISR", "xEventGroupClearBitsFromISR",
         "xStreamBufferSend", "xStreamBufferReceive", "xStreamBufferSendFromISR",
         "xStreamBufferReceiveFromISR", "xStreamBufferSetTriggerLevel", "vStreamBufferDelete"}
_QUEUE_KINDS = {0: "queue", 1: "mutex", 2: "semaphore", 3: "semaphore", 4: "mutex", 5: "queue_set"}
_STREAM_KINDS = {0: "stream_buffer", 1: "message_buffer", 2: "batching_stream_buffer"}
_INSTANCE_APIS = _TASK_CREATE | _OBJECT_CREATE.keys() | _USES
# Where whole-program inlining dissolved xTaskCreate into its caller, the task
# entry still reaches the kernel's task initializer: prvInitialiseNewTask
# takes it in r0 (pvParameters in r3), the port's pxPortInitialiseStack in r1
# (pvParameters in r2). Only a known Thumb pointer there is a registration;
# an argument forwarded from a creation API is that API's registration.
_TASK_INIT = {"prvInitialiseNewTask": (A.ARM_REG_R0, A.ARM_REG_R3),
              "pxPortInitialiseStack": (A.ARM_REG_R1, A.ARM_REG_R2)}
TERMINATE = {"vTaskDelete", "abort", "_exit", "exit", "__assert_func",
             "__assert_fail", "__stack_chk_fail", "k_panic"}
_ARGS = (A.ARM_REG_R0, A.ARM_REG_R1, A.ARM_REG_R2, A.ARM_REG_R3)
_CALLER_SAVED = (*_ARGS, A.ARM_REG_R12, A.ARM_REG_LR)


@dataclass(frozen=True)
class TaskInstance:
    creation_pc: int
    entry: int
    caller_context: tuple[int, ...] = ()
    # The register that holds pvParameters at creation_pc.
    parameter_register: int = A.ARM_REG_R3


@dataclass
class RtosInstances:
    task_instances: list[TaskInstance]
    registrations: list[dict]
    objects: list[dict]
    uses: list[dict]
    handle_stores: list[dict]
    # Task entries seen only at the kernel's task initializer (whole-program
    # inlining dissolved the creation API). They weight a static profile;
    # they are not registrations, so no rewrite may rely on them.
    initializer_tasks: list[TaskInstance] = field(default_factory=list)
    initializer_rows: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class ArgValue:
    index: int


@dataclass(frozen=True)
class StackValue:
    offset: int


@dataclass(frozen=True)
class HandleValue:
    creation_pc: int


@dataclass(frozen=True)
class GlobalValue:
    address: int


def _offset(value, disp):
    if isinstance(value, int):
        return (value + disp) & 0xffffffff
    if isinstance(value, StackValue):
        return StackValue(value.offset + disp)
    return None


def memory_address(insn, mem, state):
    if mem.index or insn.writeback:
        return None
    base = (insn.address + 4) & ~3 if mem.base == A.ARM_REG_PC else state.get(mem.base)
    return _offset(base, mem.disp)


def _operand(op, state):
    if op.type == A.ARM_OP_IMM:
        return op.imm
    if op.type == A.ARM_OP_REG and not op.shift.value:
        return state.get(op.reg)
    return None


def join_states(a, b):
    return {k: v for k, v in a.items() if b.get(k) == v}


def _memory_key(address):
    if isinstance(address, int):
        return ('global', address)
    if isinstance(address, StackValue):
        return ('stack', address.offset)
    return None


def _store(state, key, value, width=4):
    # Unknown alias/width kills all tracked memory. A partial write kills
    # every overlapping word. Only exact complete word stores generate facts.
    for k in tuple(state):
        if isinstance(k, tuple) and (key is None or
                (key[0] == k[0] and k[1] < key[1] + width and key[1] < k[1] + 4)):
            del state[k]
    if key is not None and width == 4 and value is not None:
        state[key] = value


class _InlinedCall:
    """The BL a function copy replaced by an inlined body, at the body's first PC."""
    id, mnemonic, cc, size, operands = A.ARM_INS_BL, "bl", A.ARM_CC_AL, 4, ()

    def __init__(self, address):
        self.address = address

    def regs_access(self):
        return (), ()


def transfer_state(image, insn, before, create_pc, leaf=()):
    st = before.copy()
    ops = insn.operands
    _, written = insn.regs_access()
    for reg in written:
        st.pop(reg, None)
    name = insn.mnemonic.split('.')[0]
    dst = ops[0].reg if ops and ops[0].type == A.ARM_OP_REG else None
    value = None
    if insn.id in (A.ARM_INS_BL, A.ARM_INS_BLX):
        for r in _CALLER_SAVED:
            st.pop(r, None)
        if leaf:
            # Replay only verified straight-line scalar leaves at the actual
            # argument/stack addresses. Unknown stores still kill all aliases.
            memory = before
            for effect in leaf:
                memory = transfer_state(image, effect, memory, False)
            for key in tuple(st):
                if isinstance(key, tuple):
                    del st[key]
            st.update((key, val) for key, val in memory.items() if isinstance(key, tuple))
        else:
            _store(st, None, None)
        if create_pc:
            st[A.ARM_REG_R0] = HandleValue(insn.address)
    elif semihosting_call(insn):
        # The debugger writes its result to r0 and may write the argument
        # block, which capstone reports as no write at all.
        st.pop(A.ARM_REG_R0, None)
        _store(st, None, None)
    elif insn.id in (A.ARM_INS_MOV, A.ARM_INS_MOVW) and len(ops) == 2:
        value = _operand(ops[1], before)
    elif insn.id == A.ARM_INS_MOVT and len(ops) == 2 and isinstance(before.get(dst), int):
        value = (before[dst] & 0xffff) | (ops[1].imm << 16)
    elif insn.id == A.ARM_INS_ADR and len(ops) == 2:
        value = (((insn.address + 4) & ~3) + ops[1].imm) & 0xffffffff
    elif insn.id in (A.ARM_INS_ADD, A.ARM_INS_SUB, A.ARM_INS_ADDW, A.ARM_INS_SUBW) and len(ops) in (2, 3):
        base = before.get(dst) if len(ops) == 2 else _operand(ops[1], before)
        if len(ops) == 3 and ops[1].type == A.ARM_OP_REG and ops[1].reg == A.ARM_REG_PC:
            base = (insn.address + 4) & ~3
        inc = _operand(ops[-1], before)
        if isinstance(inc, int):
            value = _offset(base, inc if insn.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW) else -inc)
    elif insn.id == A.ARM_INS_LDR and len(ops) == 2 and ops[1].type == A.ARM_OP_MEM:
        addr = memory_address(insn, ops[1].mem, before)
        key = _memory_key(addr)
        if key in before:
            value = before[key]
        elif isinstance(addr, int):
            if any(lo <= addr and addr + 4 <= hi for lo, hi in image.readonly_ranges):
                raw = image.read(addr, 4)
                if raw is not None:
                    value = int.from_bytes(raw, 'little')
            else:
                value = GlobalValue(addr)
    elif name in ('str', 'strb', 'strh') and len(ops) == 2 and ops[1].type == A.ARM_OP_MEM:
        _store(st, _memory_key(memory_address(insn, ops[1].mem, before)), before.get(dst),
               {'str': 4, 'strb': 1, 'strh': 2}[name])
    elif insn.id in (A.ARM_INS_PUSH, A.ARM_INS_POP):
        sp = before.get(A.ARM_REG_SP)
        if isinstance(sp, StackValue):
            n = 4 * len(ops)
            new = sp.offset - n if insn.id == A.ARM_INS_PUSH else sp.offset + n
            for idx, op in enumerate(ops):
                key = ('stack', (new if insn.id == A.ARM_INS_PUSH else sp.offset) + idx * 4)
                if insn.id == A.ARM_INS_PUSH:
                    _store(st, key, before.get(op.reg))
                elif key in before:
                    st[op.reg] = before[key]
            st[A.ARM_REG_SP] = StackValue(new)
        elif insn.id == A.ARM_INS_PUSH:
            _store(st, None, None)
    elif (name.startswith(('str', 'stm', 'vst')) or
          any(op.type == A.ARM_OP_MEM and op.access & CS_AC_WRITE for op in ops)):
        _store(st, None, None)
    if dst is not None and value is not None:
        st[dst] = value
    # Popped/deallocated slots may be reused by interrupt entry or another
    # activation. Subsequent growth of SP's frame does not restore those facts.
    sp = st.get(A.ARM_REG_SP)
    for key in tuple(st):
        if (isinstance(key, tuple) and key[0] == "stack"
                and (not isinstance(sp, StackValue) or key[1] < sp.offset)):
            del st[key]
    return join_states(before, st) if predicated(insn) else st


def value_states(program, func, insns, edges, initial=None, inlined=None):
    """Must facts at each reachable PC. Conflicting incoming values become unknown.

    ``initial`` replaces the entry state. ``inlined`` maps a PC to the
    ``(callee, api)`` of an inlined call there, which transfers as that BL did;
    the caller gives that PC one edge, to the call's continuation.
    """
    if initial is None:
        initial = {reg: ArgValue(i) for i, reg in enumerate(_ARGS)}
        initial[A.ARM_REG_SP] = StackValue(0)
    states = {func.start: initial}
    pending = deque([func.start] if func.start in edges else [])
    while pending:
        pc = pending.popleft()
        if inlined and pc in inlined:
            callee, api = inlined[pc]
            leaf = program.leaf_body(callee) if api is None and callee in program.funcs else ()
            after = transfer_state(program.image, _InlinedCall(pc), states[pc], api in _OBJECT_CREATE, leaf)
        else:
            callee = program.calls[func.start].get(pc)
            leaf = program.leaf_body(callee) if callee is not None and pc not in program.api else ()
            after = transfer_state(program.image, insns[pc], states[pc], pc in program.objects, leaf)
        for dst in edges[pc]:
            if dst not in edges:
                continue
            old = states.get(dst)
            merged = after if old is None else join_states(old, after)
            if old != merged:
                states[dst] = merged
                pending.append(dst)
    return states


def copy_entry_state(copy, original_insns, original_states):
    """Entry state of a function copy entered behind its entry branch.

    Such a copy starts with a branch to the instruction where its original left
    off, so its entry state is the join of the original's states at each branch
    into the copy. None for any other copy, or if no reachable branch enters it.
    """
    if copy.entered_at_start or any(copied == copy.start for _, copied in copy.instruction_map):
        return None
    entering = [original_states[pc] for pc, ins in original_insns.items() if pc in original_states
                and ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ) and direct_target(ins) == copy.start]
    return reduce(join_states, entering) if entering else None


class Program:
    """Lightweight cross-reference index; disassembly is retained per active routine."""

    def __init__(self, image):
        self.image = image
        self.md = thumb_decoder()
        self.ranges = image.code_ranges()
        self.funcs = {}
        self.names = defaultdict(set)
        for f in image.funcs:
            self.funcs.setdefault(f.start, f)
            self.names[f.name].add(f.start)
        api_names = _TASK_CREATE | _OBJECT_CREATE.keys() | _USES | TERMINATE
        apis = {pc: name for name in sorted(api_names) for pc in self.names[name]}
        # A call to a function copy of an API, or to an adapter that stands
        # for one (static-constructors), is a call to that API, with its arguments.
        names_at = {pc: name for name, pcs in self.names.items() for pc in pcs if len(pcs) == 1}
        for start, kind, original in image.origins:
            if kind in ("copy", "adapter") and names_at.get(original) in api_names and start in self.funcs:
                apis[start] = names_at[original]
        self.api_names = apis
        # An adapter's own calls are the API's implementation, not creations or uses.
        self.adapters = {start for start, kind, _ in image.origins if kind == "adapter"}
        # Kernel task initializers (also compiler clones such as .constprop.0).
        self.task_inits = {pc: _TASK_INIT[name.split(".", 1)[0]] for name, pcs in self.names.items()
                           if name.split(".", 1)[0] in _TASK_INIT for pc in pcs}
        # Function copies whose original is a function here: start -> CopyOrigin.
        self.copies = {c.start: c for c in image.copies if c.start in self.funcs and c.original in self.funcs}
        self.copies_of = defaultdict(list)
        for c in self.copies.values():
            self.copies_of[c.original].append(c.start)
        self.calls = defaultdict(dict)
        self.callers = defaultdict(list)
        self.api = {}
        self.api_entries = {}
        self.terminals = set()
        self.objects = set()
        self.leaf_body = lru_cache(maxsize=128)(self._leaf_body)

        @lru_cache(maxsize=None)
        def target(addr):
            api = resolve_veneer(image, addr, apis, self.ranges, self.md)
            return (api, apis[api]) if api is not None else (
                resolve_veneer(image, addr, self.funcs, self.ranges, self.md), None)

        for f in self.funcs.values():
            insns = self.decode(f)
            for pc, insn in insns.items():
                if insn.id not in (A.ARM_INS_BL, A.ARM_INS_B):
                    continue
                addr = direct_target(insn)
                if addr is None:
                    continue
                if insn.id == A.ARM_INS_B and f.start <= addr < f.end:
                    continue
                callee, api = target(addr)
                if callee is None:
                    continue
                self.calls[f.start][pc] = callee
                self.callers[callee].append((f.start, pc))
                if api is not None:
                    self.api[pc] = api
                    self.api_entries[pc] = callee
                    if api in TERMINATE:
                        self.terminals.add(addr)
                    elif api in _OBJECT_CREATE:
                        self.objects.add(pc)

    def decode(self, func):
        return decode_function(self.image, func, self.ranges, self.md)

    def body(self, pointer):
        return resolve_function(self.image, pointer & ~1, self.funcs, self.ranges, self.md)

    def _leaf_body(self, addr):
        """Straight-line register/word-memory routines whose writes can be replayed."""
        func = self.funcs[addr]
        insns = self.decode(func)
        ops = {A.ARM_INS_PUSH, A.ARM_INS_POP, A.ARM_INS_MOV, A.ARM_INS_MOVT, A.ARM_INS_MOVW,
               A.ARM_INS_ADD, A.ARM_INS_SUB, A.ARM_INS_ADR, A.ARM_INS_ADDW, A.ARM_INS_SUBW,
               A.ARM_INS_LDR, A.ARM_INS_STR, A.ARM_INS_STRH, A.ARM_INS_STRB, A.ARM_INS_NOP}
        pc, body = addr, []
        while pc in insns:
            i = insns[pc]
            if predicated(i):
                break
            if i.id == A.ARM_INS_BX and i.operands[0].reg == A.ARM_REG_LR:
                return tuple(body)
            if i.id == A.ARM_INS_POP and A.ARM_REG_PC in i.regs_access()[1]:
                return tuple(body)
            if (i.id not in ops and i.mnemonic != "nop") or A.ARM_REG_PC in i.regs_access()[1]:
                break
            body.append(i)
            pc += i.size
        return ()

    def cfg(self, func, insns):
        tables = jump_tables(self.image, func, insns)
        return (*reachable(func, insns, self.terminals, tables), tables)


def discover_instances(program):
    """Recover direct registrations, including parameter-forwarding wrappers.

    Each resolved wrapper call context is evidence of a possible task, not a
    claim that the wrapper has no other callers (including indirect callers).

    A function copy has its original's semantics, and each original call
    site counts once, where it runs. A copy entered at its start (direct
    callers or a task registration) supersedes its original. A copy entered
    from inside its original (cutpoint or reused branch) runs only what the
    original no longer reaches; the original keeps the code before that
    crossing, and the copy's entry state is the original's at the crossing.
    A call the copy inlined still counts as that call, at the body's first PC.
    Calls inside inlined bodies belong to the callee and are not counted.
    """
    rows, tasks, objects, uses, stores = [], [], [], [], []
    init_tasks, init_rows = [], []
    image = program.image
    copies = program.copies
    superseded = {c.original for c in copies.values() if c.entered_at_start}
    maps = {start: (dict(c.instruction_map), {b: a for a, b in c.instruction_map}) for start, c in copies.items()}
    # A call a copy inlined still passes its arguments to the callee.
    inlined_callers = defaultdict(list)
    for start, c in copies.items():
        for site, callee, _ in c.inlined:
            if site in maps[start][0]:
                inlined_callers[callee].append((start, maps[start][0][site]))

    @lru_cache(maxsize=32)
    def facts(start):
        f = program.funcs[start]
        insns = program.decode(f)
        edges, _, _ = program.cfg(f, insns)
        copy = copies.get(start)
        if copy is None:
            return insns, value_states(program, f, insns, edges), {}
        forward, back = maps[start]
        inlined = {}
        for site, callee, tail in copy.inlined:
            at = forward.get(site)
            if at in edges:
                inlined[at] = (callee, program.api_names.get(callee))
                after = None if tail else forward.get(site + 4)
                edges[at] = () if after is None else (after,)
        initial = None if copy.entered_at_start else copy_entry_state(copy, *facts(copy.original)[:2])
        return insns, value_states(program, f, insns, edges, initial, inlined), inlined

    @lru_cache(maxsize=None)
    def kept_by_original(start):
        """Original PCs that still run in the original of copy ``start``."""
        copy = copies[start]
        return frozenset() if copy.entered_at_start else frozenset(facts(copy.original)[1])

    def counted(owner, pc):
        if owner in copies:
            source = maps[owner][1].get(pc)
            return source is not None and source not in kept_by_original(owner)
        return owner not in superseded

    def semantic(owner):
        return copies[owner].original if owner in copies else owner

    def callers_of(owner):
        for target in (owner, *program.copies_of.get(owner, ())):
            for caller, pc in (*program.callers.get(target, ()), *inlined_callers.get(target, ())):
                if (target == owner or caller != owner) and counted(caller, pc):
                    yield caller, pc

    def origins(start, value):
        pending = [(semantic(start), value, ())]
        while pending:
            owner, fact, context = pending.pop()
            if not isinstance(fact, ArgValue):
                yield fact, context
                continue
            yield None, context  # other indirect/external callers remain unknown
            for caller, pc in callers_of(owner):
                if pc in context:
                    continue
                _, states, _ = facts(caller)
                if pc in states:
                    pending.append((semantic(caller), states[pc].get(_ARGS[fact.index]), (*context, pc)))

    # Original PCs that run in a copy entered from inside the original.
    moved = defaultdict(set)
    for start, copy in copies.items():
        if not copy.entered_at_start:
            moved[copy.original].update(maps[start][0])
    for owner in [*program.calls, *(s for s in copies if s not in program.calls)]:
        if owner in superseded or owner in program.adapters:
            continue
        calls = {pc: (callee, program.api.get(pc)) for pc, callee in program.calls.get(owner, {}).items()}
        inlined = {}
        if owner in copies:
            inlined = facts(owner)[2]
            calls = {pc: site for pc, site in {**calls, **inlined}.items() if counted(owner, pc)}
        if any(api is None and callee in program.task_inits for callee, api in calls.values()):
            _, states, _ = facts(owner)
            for pc in sorted(calls):
                callee, api = calls[pc]
                if api is not None or callee not in program.task_inits:
                    continue
                entry_register, parameter_register = program.task_inits[callee]
                value = states.get(pc, {}).get(entry_register)
                entry = program.body(value) if isinstance(value, int) and value & 1 else None
                if entry is not None:
                    init_tasks.append(TaskInstance(pc, entry, (), parameter_register))
                    init_rows.append(dict(registrar=program.funcs[owner].name, call_pc=hex(pc),
                                          api_entry=hex(callee), status="initializer_entry", entry=hex(entry),
                                          pointer=hex(value), via=program.funcs[callee].name.split(".", 1)[0]))
        if not any(api in _INSTANCE_APIS for _, api in calls.values()):
            continue
        func = program.funcs[owner]
        insns, states, _ = facts(owner)
        previous = {i.address + i.size: i for i in insns.values()}
        for pc in sorted(calls):
            callee, api = calls[pc]
            if api not in _INSTANCE_APIS:
                continue
            state = states.get(pc)
            row = dict(registrar=func.name, call_pc=hex(pc), api_entry=hex(callee))
            if owner in copies:
                row["original_call_pc"] = hex(maps[owner][1][pc])
                if pc in inlined:
                    row["inlined"] = True
            if api in _TASK_CREATE:
                if state is None:
                    if pc not in moved[owner]:  # else counted where the copy runs it
                        rows.append(dict(row, status="unreachable_or_unresolved_registration"))
                    continue
                for val, ctx in origins(owner, state.get(A.ARM_REG_R0)):
                    entry = program.body(val) if isinstance(val, int) and val & 1 else None
                    evidence = dict(row)
                    if ctx:
                        evidence["wrapper_calls"] = [hex(c) for c in reversed(ctx)]
                    prev = previous.get(pc)
                    if (prev is not None and prev.id == A.ARM_INS_LDR and len(prev.operands) == 2
                            and prev.operands[0].reg == A.ARM_REG_R0
                            and prev.operands[1].type == A.ARM_OP_MEM
                            and prev.operands[1].mem.base == A.ARM_REG_PC and not predicated(prev)
                            and isinstance(val, int)):
                        literal = memory_address(prev, prev.operands[1].mem, {})
                        raw = image.read(literal, 4) if isinstance(literal, int) else None
                        if raw and int.from_bytes(raw, 'little') == val:
                            evidence["literal"] = hex(literal)
                    if isinstance(val, int):
                        evidence["pointer"] = hex(val)
                    if entry is None:
                        rows.append(dict(evidence, status="unresolved_task_pointer"))
                    else:
                        tasks.append(TaskInstance(pc, entry, ctx))
                        rows.append(dict(evidence, status="resolved", entry=hex(entry)))
            elif state is not None and api in _OBJECT_CREATE:
                kind = _OBJECT_CREATE[api]
                row = {**row, "api": api, "identity": hex(pc)}
                if api in ("xQueueGenericCreate", "xQueueGenericCreateStatic",
                           "xStreamBufferGenericCreate", "xStreamBufferGenericCreateStatic"):
                    # Arm AAPCS32: the queue type is the fifth word for the
                    # static constructor. Stream constructors both use R2.
                    static_queue = api == "xQueueGenericCreateStatic"
                    sp = state.get(A.ARM_REG_SP)
                    key = _memory_key(sp) if static_queue else A.ARM_REG_R2
                    value = state.get(key)
                    queue = api.startswith("xQueue")
                    kinds = _QUEUE_KINDS if queue else _STREAM_KINDS
                    kind = kinds.get(value, "queue_family" if queue else "stream_buffer_family")
                    row["type_argument"] = {"location": "[sp]" if static_queue else "r2",
                                            "value": value if isinstance(value, int) else None}
                objects.append({**row, "kind": kind})
            elif state is not None:
                for val, ctx in origins(owner, state.get(A.ARM_REG_R0)):
                    use = {**row, "api": api, "status": "unknown_handle"}
                    if ctx:
                        use["wrapper_calls"] = [hex(c) for c in reversed(ctx)]
                    if isinstance(val, HandleValue):
                        use.update(status="local_creation_flow", creation_pc=hex(val.creation_pc))
                    elif isinstance(val, GlobalValue):
                        use.update(status="global_storage", storage=hex(val.address))
                    uses.append(use)
        for pc, state in states.items():
            insn = insns.get(pc)
            if insn is None or insn.id != A.ARM_INS_STR or len(insn.operands) != 2 or not counted(owner, pc):
                continue
            reg, mem = insn.operands
            if mem.type != A.ARM_OP_MEM:
                continue
            val = state.get(reg.reg)
            addr = memory_address(insn, mem.mem, state)
            if isinstance(addr, int) and isinstance(val, HandleValue):
                stores.append(dict(pc=hex(pc), storage=hex(addr), creation_pc=hex(val.creation_pc)))
    # An initializer call that a creation API makes for its own registration
    # adds nothing.
    known = {t.entry for t in tasks}
    keep = [i for i, t in enumerate(init_tasks) if t.entry not in known]
    return RtosInstances(tasks, rows, objects, uses, stores, [init_tasks[i] for i in keep],
                         [init_rows[i] for i in keep])
