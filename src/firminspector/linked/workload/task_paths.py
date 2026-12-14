"""Task registration and per-task wait observations from direct binary call paths."""

from collections import defaultdict

from ..catalog import wait_operand
from .arguments import source_constants


def recover_forwarded_entries(flow, registration_sites, roots, names):
    """Recover positive registrations through wrappers with otherwise unknown entry operands.

    A known call into a wrapper establishes that registration in that context.
    An external entry into the original wrapper can still supply a different
    callback, so the original unresolved-registration diagnostic is retained.
    """
    if not registration_sites:
        return
    parents = defaultdict(set)
    for owner, edges in flow.edges.items():
        for dest in edges.values():
            parents[dest].add(owner)
    relevant = set(registration_sites)
    pending = list(relevant)
    while pending:
        new = parents[pending.pop()] - relevant
        pending.extend(new)
        relevant.update(new)

    seeds = {(owner, ()) for owner in registration_sites}
    for owner in sorted(relevant):
        edges = {pc: dest for pc, dest in flow.edges.get(owner, {}).items() if dest in relevant}
        if not edges:
            continue
        for pc, words in flow.calls(owner, {}, edges).items():
            if words:
                seeds.add((edges[pc], tuple(sorted(words.items()))))
    indices = {pc: index for sites in registration_sites.values() for pc, index in sites.items()}
    for root, arguments in sorted(seeds):
        values, _ = flow.walk(root, dict(arguments), registration_sites, owners=relevant)
        for pc, words in values.items():
            value = words.get(indices[pc], 0)
            if value & 1 and value & ~1 in names:
                roots[value & ~1].add(pc)


def describe_tasks(flow, roots, operations, names, incomplete, calls, layouts, kernel):
    indices = {pc: index for index, pc in enumerate(sorted(calls))}
    # An outer call with a proven forwarding prefix is already an observation
    # of its terminal service. Other paths into that helper still see its own site.
    wrappers = {pc: dest for edges in flow.edges.values() for pc, dest in edges.items()
                if pc in calls and calls[pc].service_site is not None}
    tasks = []
    for entry in sorted(roots):
        values, seen = flow.walk(entry, {}, operations, terminal_edges=wrappers)
        observations = []
        for pc, words in sorted(values.items()):
            call = calls[pc]
            index = wait_operand(kernel, call.service)
            if index is None:
                continue
            if pc in wrappers:
                words = flow.calls(wrappers[pc], words, (call.service_site,)).get(call.service_site, {})
            timeout = source_constants(words, layouts.get(call.service, {})).get(index, call.constants.get(index))
            observation = {"site": indices[pc], "wait": "unknown"}
            if timeout is not None:
                observation.update(wait="may_wait" if timeout else "no_wait", timeout=timeout)
            observations.append(observation)
        tasks.append({"entry": names[entry], "entry_address": hex(entry),
                      "registrations": [hex(pc) for pc in sorted(roots[entry])],
                      "services": sorted(indices[pc] for pc in values), "wait_observations": observations,
                      # A registered hook runs inside a call, outside the walk (workload.hooks).
                      "complete_call_walk": not bool(seen & incomplete) and not any(calls[pc].hooks
                                                                                    for pc in values)})
    return tasks
