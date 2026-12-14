"""Identify direct RTOS operations, calling contexts and proven AAPCS words."""
from collections import defaultdict

from capstone import arm as A

from ..catalog import entry_operand, wait_operand
from ..common.elf import decode_bl
from ..common.thumb import iter_thumb_functions
from ..freertos.caller_facts import computed_jump
from .arguments import argument_words, parameter_layouts, source_constants
from .forwarding import add_forwarded
from .hooks import HOOK_KERNELS, Hooks
from .context_flow import CallContexts
from .task_paths import describe_tasks, recover_forwarded_entries
from .model import ServiceCall, Workload


def function_symbol(image, name):
    rows = image.symbols.get(name, ())
    if len(rows) == 1:
        addr, size, kind = next(iter(rows))
        pc = addr & ~1
        if (kind == "STT_FUNC" and addr & 1 and size and
                any(seg["p_flags"] & 1 and seg["p_vaddr"] <= pc and pc + size <= seg["p_vaddr"] + seg["p_filesz"]
                    for seg in image.loads)):
            return pc, size
    return None


def _destination(owner, ins):
    if ins.id == A.ARM_INS_BL:
        return decode_bl(ins.address, bytes(ins.bytes))
    if ins.id == A.ARM_INS_B and ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID):
        target = ins.operands[-1].imm & 0xffffffff
        if target != owner:
            return target
    return None


def infer(image, profile, options):
    """A named service and exact transfer identify an operation; register facts come from CFG meets."""
    functions = list(iter_thumb_functions(image))
    bodies = {(entry, size): body for entry, size, body in functions}
    symbols = {name: symbol for name in sorted(image.symbols) if (symbol := function_symbol(image, name))}
    layouts = parameter_layouts(image, profile, symbols)
    names = {}
    for name, (entry, _) in symbols.items():
        names.setdefault(entry, name)
    # Distinct translation units may each define a local "worker". A linked
    # task pointer or transfer still identifies the exact function by address.
    for name, rows in sorted(image.symbols.items()):
        for address, size, kind in rows:
            if kind == "STT_FUNC" and address & 1 and (address & ~1, size) in bodies:
                names.setdefault(address & ~1, name)
    services, registrations = defaultdict(list), {}
    for service in profile.services:
        if service.name in symbols:
            services[symbols[service.name][0]].append(service)
    for name, (addr, _) in symbols.items():
        index = entry_operand(profile.name, name)
        if index is not None:
            registrations[addr] = index
    hooks = Hooks(image, profile.name, functions, options) if profile.name in HOOK_KERNELS else None
    graph, roots, operations = defaultdict(dict), defaultdict(set), defaultdict(set)
    registration_sites = defaultdict(dict)
    unresolved, incomplete = set(), set()
    calls, callers, targets = {}, {}, {}
    for owner, size, body in functions:
        # Unmapped ranges, indirect calls and computed branches can conceal other operations.
        if sum(ins.size for ins in body.values()) != size:
            incomplete.add(owner)
        for pc, ins in body.items():
            dest = _destination(owner, ins)
            if dest is None:
                if (ins.id == A.ARM_INS_BLX or computed_jump(ins)
                        or ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ)
                        and ins.operands[-1].imm & 0xffffffff not in body):
                    incomplete.add(owner)
                continue
            if dest not in services and dest not in registrations:
                if dest in names:
                    graph[owner][pc] = dest
                elif ins.id == A.ARM_INS_BL or dest not in body:
                    incomplete.add(owner)
                continue
            words = argument_words(image, pc, functions, immutable_literals=options.get("immutable_literals", False),
                                   aapcs_calls=options.get("aapcs_calls", False),
                                   stack_arguments=options.get("aapcs_stack_arguments", False),
                                   referenced_indirect_targets=options.get("referenced_indirect_targets", False))
            if dest in registrations:
                addr = words.get(registrations[dest], 0)
                if addr & 1 and (addr & ~1) in names:
                    roots[addr & ~1].add(pc)
                else:
                    unresolved.add(pc)
                    registration_sites[owner][pc] = registrations[dest]
            if dest not in services:
                continue
            operations[owner].add(pc)
            service = services[dest][0]
            symbol = symbols[service.name]
            target_body = bodies.get(symbol, {})
            reason = None
            if len(services[dest]) != 1:
                reason = "ambiguous_service_alias"
            elif pc in calls:
                reason = "ambiguous_caller"
                previous, _ = callers[pc]
                operations[previous].discard(pc)
                incomplete.add(previous)
            elif dest not in target_body:
                reason = "no_thumb_mapping_for_service"
            if reason:
                incomplete.add(owner)
                operations[owner].discard(pc)
            constants = source_constants(words, layouts.get(service.name, {})) if reason is None else {}
            wait = None
            index = wait_operand(profile.name, service.name)
            if index is not None:
                wait = "unknown" if index not in constants else "may_wait" if constants[index] else "no_wait"
            # A registered hook runs inside the call, outside the task's walk.
            ran = tuple(sorted(hooks.hooks_at(dest))) if hooks is not None and reason is None else ()
            if ran:
                incomplete.add(owner)
            calls[pc] = ServiceCall(pc, names.get(owner, hex(owner)), service.subsystem, service.name,
                                    words, constants, wait, reason, hooks=ran)
            callers[pc] = owner, body
            targets[pc] = (*symbol, target_body)
    contexts = CallContexts(image, functions, options, graph)
    add_forwarded(contexts, calls, callers, targets, operations, layouts, profile.name, names)
    recover_forwarded_entries(contexts, registration_sites, roots, names)
    tasks = describe_tasks(contexts, roots, operations, names, incomplete, calls, layouts, profile.name)
    return Workload(profile.name, dict(sorted(calls.items())), tasks,
                    [hex(pc) for pc in sorted(unresolved)], callers, targets)
