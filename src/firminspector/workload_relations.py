"""Static task contexts and handle sources at linked RTOS service calls.

A registration PC identifies a creation site. A load from mutable handle
storage can identify a common slot and candidate producer, never its lifetime.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A

from .call_context import _Flash, _formal_states, _word
from .linked.freertos.caller_facts import it_members
from .linked.freertos.discovery.cfg import direct_target
from .linked.freertos.discovery.instances import ArgValue, GlobalValue, HandleValue, StackValue
from .thumb_sites import candidate_sites, decode_function


@dataclass(frozen=True)
class _ReadArgument:
    index: int
    offset: int


@dataclass(frozen=True)
class _FrameAddress:
    owner: int
    offset: int


@dataclass(frozen=True)
class _FrameSlot:
    owner: int
    offset: int


@dataclass(frozen=True)
class _HeapBlock:
    site: int
    size: int


@dataclass(frozen=True)
class _HeapField:
    block: _HeapBlock
    offset: int


@dataclass(frozen=True)
class _ReadSpill:
    slot: _FrameSlot
    offset: int


@dataclass(frozen=True)
class _StoredHandle:
    handle: HandleValue
    slot: _FrameSlot
    store: int


@dataclass(frozen=True)
class _SpilledParameter:
    value: object
    # Each step is the frame word, formal index, and set of supporting stores.
    spills: tuple


def _dereference(base, offset, image):
    if isinstance(base, _SpilledParameter):
        result = _dereference(base.value, offset, image)
        return _SpilledParameter(result, base.spills) if result is not None else None
    if isinstance(base, _HeapBlock) and offset % 4 == 0 and 0 <= offset <= base.size - 4:
        return _HeapField(base, offset)
    if isinstance(base, _FrameAddress):
        return _FrameSlot(base.owner, base.offset + offset)
    if isinstance(base, int) and 0 <= base + offset <= 0xfffffffc:
        word = image.word(base + offset)
        return GlobalValue(base + offset) if word is None else word


def _substitute(value, arguments, image, owner):
    if isinstance(value, ArgValue):
        return arguments[value.index] if value.index < len(arguments) else None
    if isinstance(value, _ReadArgument):
        base = arguments[value.index] if value.index < len(arguments) else None
        return _dereference(base, value.offset, image)
    return _FrameAddress(owner, value.offset) if isinstance(value, StackValue) else value


# These AAPCS interfaces consume no stack arguments. The queue and stream
# calls copy their buffer synchronously, from its starting address forwards.
_NO_STACK_ARGS = {
    "vPortEnterCritical", "vPortExitCritical", "vTaskDelay", "uxQueueMessagesWaiting",
    "uxQueueSpacesAvailable", "xQueueGenericSend", "xQueueReceive", "xQueuePeek",
    "xStreamBufferSend", "xStreamBufferReceive", "xStreamBufferSpacesAvailable",
    "xStreamBufferBytesAvailable", "xQueueSemaphoreTake", "xQueueTakeMutexRecursive",
    "xQueueGiveMutexRecursive",
}
_BUFFER_CALLS = {"xQueueGenericSend", "xQueueReceive", "xQueuePeek", "xStreamBufferSend", "xStreamBufferReceive"}
_STORE_BYTES = {A.ARM_INS_STR: 4, A.ARM_INS_STRH: 2, A.ARM_INS_STRB: 1, A.ARM_INS_STRD: 8}


def _spill_ceiling(image, owner, body, states):
    """Bound private spills below every local buffer passed to a verified copying API."""
    frame = {A.ARM_REG_SP}
    moves = {A.ARM_INS_MOV, A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW}
    for ins in body.values():
        ops = ins.operands
        if (ins.id in moves and len(ops) >= 2 and ops[0].reg in (A.ARM_REG_R7, A.ARM_REG_R11)
                and ops[1].type == A.ARM_OP_REG and ops[1].reg == A.ARM_REG_SP):
            frame.add(ops[0].reg)
    limit = 0
    conditional = it_members(dict(sorted(body.items())))
    for pc in states:
        ins, ops = body[pc], body[pc].operands
        if any(op.type == A.ARM_OP_MEM and op.mem.index in frame for op in ops):
            return None
        if not any(op.type == A.ARM_OP_REG and op.reg in frame for op in ops):
            continue
        if ins.id == A.ARM_INS_POP or (ins.id == A.ARM_INS_PUSH and pc == owner):
            continue
        if (ins.id in moves and ops[0].reg in frame and
                all(op.type == A.ARM_OP_IMM or op.type == A.ARM_OP_REG and op.reg in frame for op in ops[1:])):
            continue
        if not (ins.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW) and len(ops) == 3 and
                ops[0].reg == A.ARM_REG_R1 and ops[1].type == A.ARM_OP_REG and ops[1].reg in frame
                and ops[2].type == A.ARM_OP_IMM and isinstance(states[pc].get(ops[1].reg), StackValue)):
            return None
        # The derived pointer must go exclusively to the buffer parameter (R1).
        # Any store, forwarding call, control transfer, or other use invalidates
        # this proof. Registers cannot retain a second copy after the operation.
        next_pc = pc + ins.size
        while next_pc in body:
            nxt = body[next_pc]
            if nxt.id == A.ARM_INS_BL:
                if (next_pc in conditional or nxt.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID)
                        or image.functions.get(direct_target(nxt)) not in _BUFFER_CALLS):
                    return None
                break
            read, written = nxt.regs_access()
            if (nxt.id not in (A.ARM_INS_MOV, A.ARM_INS_MOVW, A.ARM_INS_LDR) or
                    A.ARM_REG_R1 in read or A.ARM_REG_R1 in written or A.ARM_REG_PC in written):
                return None
            next_pc += nxt.size
        else:
            return None
        limit = min(limit, states[pc][ops[1].reg].offset + ops[2].imm)
    return limit


def _relevant_callers(image, targets, owners):
    """A cheap overapproximation for pruning. Confirm every visited transfer by decoding."""
    if not owners or not all(owner in image.sizes for owner in owners):
        return None
    parents = defaultdict(set)
    for pc, dst in candidate_sites(image, targets).items():
        owner = image.owner(pc)
        if owner is not None and owner != dst:
            parents[dst].add(owner)
    pending = list(owners)
    result = set(pending)
    while pending:
        callers = parents[pending.pop()] - result
        pending.extend(callers)
        result.update(callers)
    return result


def _checked_local_return(body, states, pc):
    """Require a returned value, optionally copied through registers or fresh frame words."""
    ins = body[pc]
    value = states[pc].get(ins.operands[0].reg)
    if not isinstance(value, HandleValue):
        return None
    cursor = value.creation_pc + body[value.creation_pc].size
    while cursor < pc:
        step = body.get(cursor)
        state = states.get(cursor)
        if not step or state is None:
            return None
        if step.id in (A.ARM_INS_LDR, A.ARM_INS_STR):
            mem = step.operands[-1]
            if mem.type != A.ARM_OP_MEM or mem.mem.index or step.writeback:
                return None
            base = state.get(mem.mem.base)
            sp = state.get(A.ARM_REG_SP)
            if (not isinstance(base, StackValue) or not isinstance(sp, StackValue) or
                    not sp.offset <= base.offset + mem.mem.disp <= -4):
                return None
        elif step.id != A.ARM_INS_MOV or any(op.type != A.ARM_OP_REG for op in step.operands):
            return None
        cursor += step.size
    return value.creation_pc if cursor == pc else None


def object_relationships(image, calls, tasks, objects, operations):
    """Relate each registration separately to operations through direct guest control flow."""
    objects_at = {r["site"]: r for r in objects}
    uses_at = {r["site"]: r for r in operations}
    graph = dict(relationships=[], unresolved=[], creation_contexts=[], handle_stores=[], traversal_limits=[],
                 interpretation="Possible direct control flow per task registration; object IDs are creation sites. "
                                "Mutable globals, frame words and pvPortMalloc parameter fields give candidate "
                                "producers. Repeated instances from one allocation site share its static identity.")
    if not (operations or objects):
        return graph
    actor_rows = [t for t in tasks if t.get("entry") is not None]
    subject_at = {r[0]: r for r in calls}
    task_sites = {t["site"] for t in tasks}
    returned_tasks = {t["site"] for t in tasks if t.get("api") in
                      ("xTaskCreateStatic", "xTaskCreateStaticAffinitySet")}
    opaque = {r[2] for r in calls}
    entry_points = {t["entry"] for t in actor_rows}
    data_ranges = getattr(image, "writable_data_ranges", ())
    def writable(address):
        return (address in image.isolated_data_words or
                any(lo <= address and address + 4 <= hi for lo, hi in data_ranges))

    named = set(image.functions) | entry_points | {r[1] for r in calls}
    creators = {obj["site"]: obj["caller_pc"] for obj in objects if obj.get("caller_pc") is not None}
    eligible = _relevant_callers(image, named, {use["caller_pc"] for use in operations} | set(creators.values()))
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    flash = _Flash(image)
    indirect_callers = set()
    frame_parameters = {}
    heap_writers = defaultdict(lambda: defaultdict(set))
    creator_owners = {r["caller_pc"] for r in objects if r.get("caller_pc") is not None}

    def extend(owner, ins, before, after):
        if owner in creator_owners:
            # A separate reaching definition can survive an opaque call only as a
            # candidate. CFG joins retain it only if the same store reached every
            # predecessor. An identifiable conflicting store retires that definition.
            sp = after.get(A.ARM_REG_SP)
            writes = ins.mnemonic.startswith(("str", "stm", "vst", "stc", "swp"))
            mem = ins.operands[-1] if writes and ins.operands else None
            base = before.get(mem.mem.base) if mem and mem.type == A.ARM_OP_MEM and not mem.mem.index and not ins.writeback else None
            width = _STORE_BYTES.get(ins.id)
            lo = base.offset + mem.mem.disp if isinstance(base, StackValue) and width is not None else None
            for key in before:
                if not isinstance(key, _FrameSlot):
                    continue
                if (not isinstance(sp, StackValue) or key.offset < sp.offset or writes and not isinstance(base, (int, _HeapBlock)) and
                        (lo is None or lo < key.offset + 4 and key.offset < lo + width)):
                    after.pop(key, None)
            if lo is not None and lo < 0 and lo % 4 == 0 and ins.id == A.ARM_INS_STR:
                value = before.get(ins.operands[0].reg)
                if isinstance(value, HandleValue):
                    key = _FrameSlot(owner, lo)
                    after[key] = _StoredHandle(value, key, ins.address)
                if isinstance(value, _HeapBlock):
                    after[_FrameSlot(owner, lo)] = value
        if ins.address in objects_at and ins.id == A.ARM_INS_BL:
            if objects_at[ins.address].get("handle_source") != "argument":
                after[A.ARM_REG_R0] = HandleValue(ins.address)
        elif ins.address in returned_tasks and ins.id == A.ARM_INS_BL:
            after[A.ARM_REG_R0] = HandleValue(ins.address)
        elif ins.id == A.ARM_INS_BL and image.functions.get(direct_target(ins)) == "pvPortMalloc":
            size = before.get(A.ARM_REG_R0)
            if isinstance(size, int) and 0 < size <= 0xffffffff:
                after[A.ARM_REG_R0] = _HeapBlock(ins.address, size)
        elif ins.id in (A.ARM_INS_LDR, A.ARM_INS_LDRD) and not ins.writeback:
            *destinations, mem = ins.operands
            if mem.type == A.ARM_OP_MEM and not mem.mem.index and not mem.subtracted:
                base = before.get(mem.mem.base)
                for i, dst in enumerate(destinations):
                    offset = mem.mem.disp + 4*i
                    if isinstance(base, ArgValue):
                        after[dst.reg] = _ReadArgument(base.index, offset)
                    elif isinstance(base, _HeapBlock):
                        field = _dereference(base, offset, image)
                        if field is not None:
                            after[dst.reg] = field
                    elif isinstance(base, _FrameSlot):
                        after[dst.reg] = _ReadSpill(base, offset)
                    elif isinstance(base, StackValue):
                        key = _FrameSlot(owner, base.offset + offset)
                        if key in frame_parameters or dst.reg not in after or isinstance(after[dst.reg], _FrameSlot):
                            after[dst.reg] = before.get(key, key)

    @lru_cache(maxsize=None)
    def summary(owner):
        """Keep only calls and observable handle stores after interpreting one function."""
        body, _, incomplete = decode_function(image, md, owner)
        if not body:
            return {}, [], True
        def local_transfer(ins, before, after):
            extend(owner, ins, before, after)
        states = _formal_states(image, flash, owner, body, local_transfer)
        # GCC -O0 commonly spills the task parameter below a separate local
        # data buffer. A call that fills that buffer cannot modify the spill.
        ceiling = _spill_ceiling(image, owner, body, states) if not incomplete else None
        if ceiling is not None:
            def preserve_spills(ins, before, after):
                local_transfer(ins, before, after)
                if (ins.id == A.ARM_INS_BL and image.functions.get(direct_target(ins)) in _NO_STACK_ARGS
                        and isinstance(sp := before.get(A.ARM_REG_SP), StackValue)):
                    for key, val in before.items():
                        if isinstance(key, tuple) and key[0] == "stack" and sp.offset <= key[1] <= ceiling - 4:
                            after[key] = val
            states = _formal_states(image, flash, owner, body, preserve_spills)
        transfers, stores = {}, []
        frame_words = defaultdict(lambda: defaultdict(list))
        for pc, state in states.items():
            ins = body[pc]
            if (not incomplete and owner in creator_owners and ins.id in (A.ARM_INS_CBZ, A.ARM_INS_CBNZ)):
                checked = _checked_local_return(body, states, pc)
                if checked in objects_at:
                    obj = objects_at[checked]
                    obj.setdefault("handle_checks", []).append(dict(kind="null_check", site=pc, instruction=ins.mnemonic))
            if ins.id in (A.ARM_INS_BL, A.ARM_INS_B):
                dst = direct_target(ins)
                if dst is not None and (ins.id == A.ARM_INS_BL or dst not in body):
                    # Up to 11 words as in find_calls; only a callee that consumes
                    # a forwarded word will use its symbolic value.
                    transfers[pc] = (dst, tuple(_word(state, i) for i in range(11)))
            if ins.id == A.ARM_INS_BLX:
                # An indirect call has an unknown callee, but its normal
                # return PC is known. The transfer already clobbers its AAPCS
                # volatile state. Keep the missing call-graph edge visible.
                indirect_callers.add(owner)
            # Record every identifiable write intersecting a frame word. A single
            # formal-argument source is a candidate after a call may have modified
            # the spill. An observed conflicting writer rules out that candidate.
            if ins.id in _STORE_BYTES:
                dest = ins.operands[-1]
                if dest.type == A.ARM_OP_MEM and not dest.mem.index and not ins.writeback:
                    base = state.get(dest.mem.base)
                    if isinstance(base, StackValue):
                        lo = base.offset + dest.mem.disp
                        source = state.get(ins.operands[0].reg)
                        origin = source if isinstance(source, (ArgValue, _FrameSlot)) and ins.id == A.ARM_INS_STR and lo % 4 == 0 else None
                        for off in range(lo & ~3, lo + _STORE_BYTES[ins.id], 4):
                            frame_words[off][origin].append(pc)
                    elif isinstance(base, _HeapBlock) and not incomplete:
                        lo = dest.mem.disp
                        hi = lo + _STORE_BYTES[ins.id]
                        for off in range(lo & ~3, hi, 4):
                            if 0 <= off <= base.size - 4:
                                value = None
                                if lo % 4 == 0 and ins.id in (A.ARM_INS_STR, A.ARM_INS_STRD):
                                    value = state.get(ins.operands[(off-lo)//4].reg)
                                if not isinstance(value, (HandleValue, _HeapField, _StoredHandle)):
                                    value = None
                                heap_writers[_HeapField(base, off)][value].add(pc)
            if ins.id == A.ARM_INS_STR and len(ins.operands) == 2 and not ins.writeback:
                src, mem = ins.operands
                if mem.type != A.ARM_OP_MEM or mem.mem.index or mem.subtracted:
                    continue
                base, value = state.get(mem.mem.base), state.get(src.reg)
                if isinstance(base, int) and isinstance(value, HandleValue):
                    address = base + mem.mem.disp
                    if 0 <= address <= 0xfffffffc and address % 4 == 0 and writable(address):
                        stores.append((pc, address, value.creation_pc))
                elif isinstance(base, StackValue) and isinstance(value, HandleValue):
                    offset = base.offset + mem.mem.disp
                    if offset < 0 and offset % 4 == 0:
                        stores.append((pc, _FrameSlot(owner, offset), value.creation_pc))
        if not incomplete:
            local_parameters = False
            for off, sources in frame_words.items():
                if len(sources) == 1 and None not in sources:
                    origin, pcs = next(iter(sources.items()))
                    frame_parameters[_FrameSlot(owner, off)] = origin, tuple(sorted(pcs))
                    local_parameters = True
            # The first iteration of a loop may still hold the original parameter,
            # while later iterations can only name its spill. Canonicalize those
            # reads to the common frame word and fill previously unresolved words.
            missing = any(pc in uses_at and any(raw[i] is None for i in uses_at[pc]["handle_args"])
                          for pc, (_, raw) in transfers.items())
            if local_parameters and missing:
                replay = _formal_states(image, flash, owner, body, preserve_spills if ceiling is not None else local_transfer)
                for pc, (dst, raw) in transfers.items():
                    transfers[pc] = dst, tuple(word if word is not None else _word(replay[pc], i)
                                               for i, word in enumerate(raw))
        return transfers, stores, incomplete

    def forwarded(value, args, owner):
        if isinstance(value, _ReadSpill):
            return _dereference(forwarded(value.slot, args, owner), value.offset, image)
        source = value
        spills = {}
        while isinstance(source, _FrameSlot) and source.owner == owner and source in frame_parameters and source not in spills:
            origin, pcs = frame_parameters[source]
            spills[source] = pcs
            source = origin
        if spills and isinstance(source, ArgValue) and source.index < len(args) and args[source.index] is not None:
            actual = args[source.index]
            steps = tuple((slot, source.index, pcs) for slot, pcs in reversed(spills.items()))
            if isinstance(actual, _SpilledParameter):
                return _SpilledParameter(actual.value, actual.spills + steps)
            return _SpilledParameter(actual, steps)
        return _substitute(value, args, image, owner)

    # The locally forwarded constructor return is a site-level fact. Writes
    # seen in unrelated functions (or through DMA) can change a mutable slot.
    slots = defaultdict(dict)
    addresses = defaultdict(set)
    task_slots = defaultdict(set)
    for owner in {r["caller_pc"] for r in objects + tasks if r.get("caller_pc") is not None}:
        _, stores, incomplete = summary(owner)
        if not incomplete:
            for pc, slot, created in stores:
                if created in task_sites:
                    task_slots[slot].add(created)
                else:
                    slots[slot].setdefault(created, set()).add(pc)

    def creation_arg(row, index):
        raw = subject_at.get(row["site"])
        if raw and isinstance(raw[3][index], int):
            return raw[3][index]
        transfers, _, incomplete = summary(row["caller_pc"])
        if not incomplete and row["site"] in transfers:
            return transfers[row["site"]][1][index]

    for obj in objects:
        arg = obj.get("storage_arg")
        if obj.get("handle_source") == "argument":
            address = obj.get("storage_address")
            if address is None and arg is not None:
                address = creation_arg(obj, arg)
            if isinstance(address, int) and address and writable(address):
                addresses[address].add(obj["site"])
    for task in tasks:
        index = {"xTaskCreate": 5, "xTaskCreateAffinitySet": 6}.get(task.get("api"))
        if index is not None:
            slot = creation_arg(task, index)
            if isinstance(slot, int) and slot and writable(slot):
                task_slots[slot].add(task["site"])
    def storage_fields(slot):
        if isinstance(slot, _FrameSlot):
            return {"frame_owner": slot.owner, "frame_offset": slot.offset}
        return {"storage": slot}

    for slot, sites in slots.items():
        for site, pcs in sorted(sites.items()):
            graph["handle_stores"].append(dict(**storage_fields(slot), object_site=site, store_sites=sorted(pcs)))

    def compatible(obj, use, role):
        if obj.get("family") != use.get("family"):
            return False
        if role == "set":
            return obj.get("kind") == "queue_set"
        if role == "member":
            return obj.get("kind") != "queue_set"
        if use["api"] in ("xQueueTakeMutexRecursive", "xQueueGiveMutexRecursive"):
            return obj.get("kind") == "recursive_mutex"
        if use["api"] == "xQueueSemaphoreTake":
            return obj.get("kind") in ("mutex", "counting", "binary")
        return True

    def binding(value, use, role):
        if isinstance(value, _HeapField):
            chain = []
            visited = set()
            while isinstance(value, _HeapField) and value not in visited:
                visited.add(value)
                writers = heap_writers[value]
                chain.append(dict(allocation_site=value.block.site, requested_bytes=value.block.size,
                                  offset=value.offset, store_sites=sorted(pc for pcs in writers.values() for pc in pcs)))
                if len(writers) != 1 or None in writers:
                    known = sorted({w.creation_pc for w in writers if isinstance(w, HandleValue)})
                    return None, "ambiguous_or_unknown_heap_field", {"parameter_fields": chain, "candidate_object_sites": known}
                value = next(iter(writers))
            if isinstance(value, _HeapField):
                return None, "cyclic_heap_field", {"parameter_fields": chain}
            obj, reason, evidence = binding(value, use, role)
            evidence["parameter_fields"] = chain
            if obj is not None or "target_task_site" in evidence:
                evidence["source_resolution"] = reason
                return obj, "mutable_heap_field_candidate", evidence
            return obj, reason, evidence
        if isinstance(value, _StoredHandle):
            obj, reason, evidence = binding(value.handle, use, role)
            evidence["reaching_store"] = dict(**storage_fields(value.slot), store_site=value.store)
            if obj is not None or "target_task_site" in evidence:
                return obj, "reaching_frame_store_candidate", evidence
            return obj, reason, evidence
        if isinstance(value, _SpilledParameter):
            obj, reason, evidence = binding(value.value, use, role)
            evidence["parameter_spills"] = [dict(**storage_fields(slot), argument=index, store_sites=list(pcs))
                                            for slot, index, pcs in value.spills]
            if obj is not None or "target_task_site" in evidence:
                evidence.setdefault("source_resolution", reason)
                return obj, "mutable_parameter_spill_candidate", evidence
            return obj, reason, evidence
        if role == "task":
            if isinstance(value, HandleValue) and value.creation_pc in returned_tasks:
                return None, "returned_task_handle", {"target_task_site": value.creation_pc}
            if isinstance(value, GlobalValue):
                sites = sorted(task_slots.get(value.address, ()))
                if len(sites) == 1 and not slots.get(value.address):
                    return None, "mutable_task_handle_slot_candidate", {"storage": value.address, "target_task_site": sites[0]}
                return None, "unknown_target_task", {"storage": value.address, "candidate_task_sites": sites}
            return None, "unknown_target_task", {}
        if isinstance(value, HandleValue):
            obj = objects_at.get(value.creation_pc)
            if obj and compatible(obj, use, role):
                return value.creation_pc, "returned_handle", {}
            return None, "incompatible_handle_family", {"producer_site": value.creation_pc}
        if isinstance(value, int):
            sites = sorted(addresses.get(value, ()))
            evidence = {"address": value, "candidate_object_sites": sites}
            if len(sites) == 1 and compatible(objects_at[sites[0]], use, role):
                return sites[0], "control_block_address", evidence
            return None, "ambiguous_or_incompatible_control_block" if sites else "unmatched_control_block", evidence
        if isinstance(value, (GlobalValue, _FrameSlot)):
            slot = value.address if isinstance(value, GlobalValue) else value
            writers = slots.get(slot, {})
            sites = sorted(writers)
            evidence = dict(**storage_fields(slot), candidate_object_sites=sites)
            if len(sites) == 1 and not task_slots.get(slot) and compatible(objects_at[sites[0]], use, role):
                evidence["store_sites"] = sorted(writers[sites[0]])
                reason = "mutable_frame_slot_candidate" if isinstance(slot, _FrameSlot) else "mutable_handle_slot_candidate"
                return sites[0], reason, evidence
            return None, "ambiguous_or_incompatible_handle_slot" if sites else "unmatched_handle_slot", evidence
        return None, "unknown_handle", {}

    seen_uses, recorded = set(), set()
    creation_pairs = set()
    for task in actor_rows:
        site, entry = task["site"], task["entry"]
        registered = subject_at.get(site)
        if registered:
            registrar = summary(registered[1])
            at_call = registrar[0].get(site)
            indices = task.get("entry_arg_indices")
            if indices is None:
                indices = (4, 5, 6) if task.get("api") in ("k_thread_create", "z_impl_k_thread_create") else (3,)
            values = []
            for index in indices:
                value = registered[3][index]
                if value is None and at_call and not registrar[2]:
                    value = _substitute(at_call[1][index], (), image, registered[1])
                values.append(value)
            params = tuple(values)
        elif task.get("origin") == "static_descriptor":
            params = tuple(task.get("entry_args", ()))
        else:
            continue
        pending = deque([(entry, params, (), ())])
        visited = set()
        while pending:
            owner, args, path, ancestors = pending.popleft()
            key = owner, args
            if key in visited:
                continue
            if owner in ancestors or len(visited) >= 2048 or len(path) >= 32:
                graph["traversal_limits"].append(dict(task_site=site, caller_pc=owner,
                                                      reason="cycle_or_context_limit"))
                continue
            visited.add(key)
            transfers, _, incomplete = summary(owner)
            if incomplete:
                graph["traversal_limits"].append(dict(task_site=site, caller_pc=owner,
                                                      reason="unresolved_control_transfer"))
            if owner in indirect_callers:
                graph["traversal_limits"].append(dict(task_site=site, caller_pc=owner,
                                                      reason="unresolved_indirect_callee"))
            for pc, (dst, raw) in transfers.items():
                if pc in creators and (site, pc) not in creation_pairs:
                    creation_pairs.add((site, pc))
                    graph["creation_contexts"].append(dict(task_site=site, object_site=pc, call_path=list(path)))
                use = uses_at.get(pc)
                if use is None:
                    if dst not in opaque and image.code(dst) and (eligible is None or dst in eligible):
                        actual = tuple(forwarded(w, args, owner) for w in raw) if not incomplete else ()
                        pending.append((dst, actual, (*path, pc), (*ancestors, owner)))
                    continue
                seen_uses.add(pc)
                for n, idx in enumerate(use["handle_args"]):
                    roles = use.get("roles") or ()
                    role = roles[n] if n < len(roles) else "handle"
                    value = forwarded(raw[idx], args, owner) if not incomplete else None
                    obj, confidence, evidence = binding(value, use, role)
                    if role == "task" and value == 0 and use["operation"] == "notify_clear":
                        confidence, evidence = "implicit_current_task", {"target_task_site": site}
                    key = (site, pc, idx, obj, confidence, evidence.get("storage"), evidence.get("address"),
                           evidence.get("target_task_site"), evidence.get("frame_owner"), evidence.get("frame_offset"),
                           tuple((f["allocation_site"], f["offset"]) for f in evidence.get("parameter_fields", ())))
                    if key in recorded:
                        continue
                    recorded.add(key)
                    row = dict(task_site=site, task_entry=entry, task_name=task.get("name"),
                               operation_site=pc, operation=use["operation"], handle_arg=idx, role=role,
                               object_site=obj, object_resolution=confidence,
                               evidence={"call_path": list(path), **evidence})
                    resolved = obj is not None or "target_task_site" in evidence
                    graph["relationships" if resolved else "unresolved"].append(row)
                if not use["handle_args"]:
                    key = (site, pc, "implicit")
                    if key not in recorded:
                        recorded.add(key)
                        current = use.get("family") == "task_notification"
                        evidence = {"call_path": list(path)}
                        if current:
                            evidence["target_task_site"] = site
                        graph["relationships" if current else "unresolved"].append(dict(
                            task_site=site, task_entry=entry, task_name=task.get("name"),
                            operation_site=pc, operation=use["operation"], handle_arg=None,
                            role="current_task" if current else "object", object_site=None,
                            object_resolution="implicit_current_task" if current else "unknown_payload_owner",
                            evidence=evidence))
    for use in operations:
        if use["site"] not in seen_uses:
            owner = use["caller_pc"]
            transfers, _, incomplete = summary(owner)
            transfer = transfers.get(use["site"])
            row = dict(task_site=None, task_entry=None, task_name=None, operation_site=use["site"],
                       operation=use["operation"], object_site=None, object_resolution="no_direct_task_path")
            # A missing actor does not invalidate local handle evidence. No
            # caller arguments or task-specific state are available here.
            for n, idx in enumerate(use["handle_args"]):
                role = (use.get("roles") or ("handle",) * len(use["handle_args"]))[n]
                value = forwarded(transfer[1][idx], (), owner) if transfer and not incomplete else None
                obj, resolution, evidence = binding(value, use, role)
                graph["unresolved"].append(dict(row, handle_arg=idx, role=role, object_site=obj,
                    evidence=dict(caller_pc=owner, handle_resolution=resolution, **evidence)))
            if not use["handle_args"]:
                graph["unresolved"].append(dict(row, evidence={"caller_pc": owner}))
    return graph
