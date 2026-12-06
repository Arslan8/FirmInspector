"""Build the object and operation inventory over validated linked call sites."""
from collections import Counter
from elftools.common.exceptions import DWARFError, ELFError

from . import workload_apis, workload_threadx, workload_zephyr
from .workload_relations import object_relationships


CATALOGS = {"FreeRTOS": workload_apis, "ThreadX": workload_threadx, "Zephyr": workload_zephyr}


def empty_graph(reason):
    return dict(coverage=reason, objects=[], operations=[], relationships=[], unresolved=[])


def stream_enum_entries(elf, targets):
    """Locate definitions whose third parameter declares the newer stream-buffer type ABI."""
    found = set()
    if not targets or not elf.has_dwarf_info(strict=True):
        return found
    try:
        info = elf.get_dwarf_info(relocate_dwarf_sections=False, follow_links=False)
        for unit in info.iter_CUs():
            source = unit.get_top_DIE().attributes.get("DW_AT_name")
            if not source or source.value.split(b"/")[-1] != b"stream_buffer.c":
                continue
            for die in unit.iter_DIEs():
                pc = die.attributes.get("DW_AT_low_pc")
                if die.tag != "DW_TAG_subprogram" or not pc or pc.value not in targets:
                    continue
                params = [p.attributes.get("DW_AT_name") for p in die.iter_children()
                          if p.tag == "DW_TAG_formal_parameter"]
                name = die.attributes.get("DW_AT_name")
                if name and name.value == targets[pc.value].encode() and len(params) >= 3 and params[2] and params[2].value == b"xStreamBufferType":
                    found.add(pc.value)
    except (DWARFError, ELFError, KeyError, ValueError, TypeError):
        return set()
    return found


def build_graph(image, calls, tasks, task_apis, catalog, tick_bits, stream_enums, declarations=()):
    objects, operations = [], []
    targets = dict(image.functions)
    services = catalog.CREATORS.keys() | catalog.OPERATIONS.keys()
    narrow_tick = tick_bits in (16, 32)
    for pc, owner, target, words, contexts, _ in calls:
        api = targets.get(target)
        caller = targets.get(owner)
        if api not in services or caller in task_apis:
            continue
        row = dict(site=pc, caller_pc=owner, caller=caller, target=target, api=api)
        if caller in services:
            outer = catalog.CREATORS.get(caller) or catalog.OPERATIONS[caller]
            inner = catalog.OPERATIONS.get(api)
            if not inner or inner.family == outer.family:
                continue
            # A timer command sending on a queue is a use of a distinct resource.
            # Preserve its implementation context even without a known calling task.
            row["origin"] = "kernel_service_implementation"
        if contexts:
            row["argument_callers"] = {str(index): sites for index, sites in contexts.items()}
        if api in catalog.CREATORS:
            spec = catalog.CREATORS[api]
            storage_arg = spec.storage_arg
            if catalog is workload_apis:
                # The timer's period precedes the rest of the fields. A 64-bit
                # TickType_t changes AAPCS alignment for all following arguments.
                layout = words
                if spec.family == "timer" and not narrow_tick:
                    layout = words[:1]
                    storage_arg = None
                kind, attrs = catalog.describe_creation(api, layout, stream_type_enum=target in stream_enums)
            else:
                kind, attrs = catalog.describe_creation(api, words)
            objects.append(dict(row, kind=kind, family=spec.family, attributes=attrs,
                                name=image.string(attrs.get("name_address")), storage_arg=storage_arg,
                                storage_address=words[storage_arg] if storage_arg is not None else None,
                                handle_source="return" if catalog is workload_apis else "argument",
                                origin="creation_site"))
        else:
            spec = catalog.OPERATIONS[api]
            # The handle positions in this catalog are stable. With unknown tick
            # width withhold FreeRTOS scalar attributes that may shift or widen.
            layout = () if catalog is workload_apis and not narrow_tick else words
            action, attrs = catalog.describe_operation(api, layout)
            if api == "vQueueAddToRegistry" and (name := image.string(words[1])):
                attrs["registry_name"] = name
            operations.append(dict(row, operation=action, family=spec.family, attributes=attrs,
                                   from_isr=spec.from_isr, handle_args=spec.handle_args, roles=spec.roles))

    # A named variable and an init call can describe the same control-block
    # storage. Keep multiple init sites visible and prefer them for binding.
    initialized = {o["storage_address"] for o in objects if o["storage_address"]}
    objects.extend(d for d in declarations if d["storage_address"] not in initialized)
    graph = object_relationships(image, calls, tasks, objects, operations)
    by_api = {r["site"]: r for r in operations}
    by_id = {r["site"]: r for r in objects}
    if catalog is workload_apis:
        registry = {}
        for edge in (*graph["relationships"], *graph["unresolved"]):
            if edge["object_site"] in by_id and edge["operation"] == "register_name":
                name = by_api[edge["operation_site"]]["attributes"].get("registry_name")
                if name:
                    registry.setdefault(edge["object_site"], set()).add(name)
        for site, names in registry.items():
            by_id[site]["registry_names"] = sorted(names)
        for edge in graph["relationships"]:
            op, obj = by_api[edge["operation_site"]], by_id.get(edge["object_site"])
            if obj and op["operation"] in ("send", "receive", "overwrite") and obj["kind"] in ("mutex", "recursive_mutex", "binary", "counting"):
                edge["operation"] = "take" if op["operation"] == "receive" else "give"
    graph.update(coverage="partial_static", objects=objects, operations=operations,
                 known_creation_apis=sorted(catalog.CREATORS.keys() & set(targets.values())),
                 known_operation_apis=sorted(catalog.OPERATIONS.keys() & set(targets.values())),
                 object_sites_by_kind=dict(sorted(Counter(r["kind"] for r in objects).items())),
                 inventory_by_origin=dict(sorted(Counter(r["origin"] for r in objects).items())))
    if catalog is workload_apis:
        graph["tick_width_bits"] = tick_bits
    return graph
