"""Service observations at direct callers of a linked argument-forwarding routine."""
from capstone import arm as A

from ..catalog import wait_operand
from .arguments import argument_words, source_constants
from .model import ServiceCall


def _forwarders(flow, calls, callers):
    wrappers = {}
    for pc, call in calls.items():
        entry, body = callers[pc]
        if call.refusal or body[pc].id != A.ARM_INS_B or pc != max(body) or len(flow.by_entry[entry]) != 1:
            continue
        size, _ = flow.by_entry[entry][0]
        if pc + body[pc].size != entry + size:
            continue
        # The whole prefix is copied at its relocated address. Restrict this
        # recognition to straight-line argument setup with one terminal service.
        if all(ins.id in (A.ARM_INS_MOV, A.ARM_INS_MOVW, A.ARM_INS_MOVT, A.ARM_INS_STR)
               for addr, ins in body.items() if addr != pc):
            wrappers[entry] = pc
    return wrappers


def add_forwarded(flow, calls, callers, targets, operations, layouts, kernel, names):
    wrappers = _forwarders(flow, calls, callers)
    for owner, edges in flow.edges.items():
        if len(flow.by_entry[owner]) != 1:
            continue
        _, body = flow.by_entry[owner][0]
        for pc, target in edges.items():
            tail = wrappers.get(target)
            if tail is None or owner == target or pc in calls:
                continue
            # Replacing this call or tail transfer requires facts valid at every entry to
            # its caller. Task-local facts alone cannot authorize that edit.
            inputs = argument_words(flow.image, pc, flow.functions, immutable_literals=flow.immutable_literals,
                                    aapcs_calls=flow.aapcs_calls, stack_arguments=flow.stack_arguments,
                                    referenced_indirect_targets=flow.referenced_indirect_targets)
            if not inputs:
                continue
            words = flow.calls(target, inputs, (tail,)).get(tail, {})
            inner = calls[tail]
            if words.items() <= inner.word_constants.items():
                continue
            constants = source_constants(words, layouts.get(inner.service, {}))
            index = wait_operand(kernel, inner.service)
            wait = None if index is None else "unknown"
            if index in constants:
                wait = "may_wait" if constants[index] else "no_wait"
            calls[pc] = ServiceCall(pc, names[owner], inner.subsystem, inner.service,
                                    words, constants, wait, None, service_site=tail, hooks=inner.hooks)
            callers[pc] = owner, body
            targets[pc] = targets[tail]
            operations[owner].add(pc)
