"""Translate FirmInspector JSON evidence into task, object and relationship views."""
from collections import Counter, defaultdict
from pathlib import Path


def _label(value):
    return str(value).replace("_", " ").capitalize()


def _rows(data, key):
    rows = data.get(key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{key} must be a list of records")
    return rows


def _integer(value, field):
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be an unsigned integer")
    return value


def _hex(value):
    return hex(_integer(value, "address"))


def _node(identifier, label, subtitle, kind, fields):
    return dict(id=identifier, label=str(label), subtitle=subtitle, kind=kind, details=fields)


def _metadata(view, fields):
    for label, value in fields.items():
        if value is not None:
            view["metadata"].append(dict(label=label, value=str(value)))


def _static(report, view):
    workload = report["workload"]
    graph = workload.get("object_graph") or {}
    view["family"] = report["rtos"].get("family") or "Unknown"
    view["status"] = graph.get("coverage") or workload.get("coverage") or "static"
    view["configuration"] = report.get("configuration", {})
    startup = workload.get("scheduler_startup", {})
    if startup.get("status") == "blocked_main_call":
        chain = ["main", *(call["callee"] for call in _rows(startup, "blocking_calls"))]
        view["startup_note"] = (
            f"On normal control flow, main cannot reach its call to {startup['scheduler']} "
            f"at {_hex(startup['site'])}. {' → '.join(chain)} reaches a permanent loop at {_hex(startup['loop_pc'])}. "
            "The graph describes code present in this firmware."
        )
    image, debug = report.get("input", {}), report.get("debug", {})
    _metadata(view, {"Architecture": image.get("machine"), "ELF class": image.get("elf_class"),
                     "Byte order": image.get("endianness"), "SHA-256": image.get("sha256"),
                     "RTOS identification": report["rtos"].get("status"),
                     "DWARF present": debug.get("present"), "DWARF enabled": debug.get("enabled"),
                     "Scope": workload.get("interpretation"), "Object coverage": graph.get("coverage"),
                     "Traversal limits reached": len(graph.get("traversal_limits", []))})
    tasks, objects = {}, {}
    for task in _rows(workload, "tasks"):
        site = _integer(task["site"], "task site")
        if site in tasks:
            raise ValueError(f"Duplicate task registration site {_hex(site)}")
        title = task.get("name") or task.get("entry_name") or f"Task at {_hex(site)}"
        subtitle = " · ".join(v for v in (task.get("entry_name") if task.get("name") else None,
                                          f"Priority {task['priority']}" if task.get("priority") is not None else None,
                                          _hex(site)) if v)
        tasks[site] = _node(f"t-{site}", title, subtitle, "task", task)
    # Older versions reported synchronization and queue sites outside object_graph.
    # Some families still report them even when the graph backend is unavailable.
    records = {}
    for row in _rows(graph, "objects"):
        site = _integer(row["site"], "object site")
        if site in records:
            raise ValueError(f"Duplicate object site {_hex(site)}")
        records[site] = row
    for key in ("semaphores", "queues", "unclassified_queue_sites"):
        for row in _rows(workload, key):
            records.setdefault(row["site"], row)
    for site, obj in records.items():
        _integer(site, "object site")
        kind = obj.get("kind") or obj.get("family") or "unknown"
        names = obj.get("registry_names") or obj.get("handle_symbols") or []
        title = obj.get("name") or (names[0] if len(names) == 1 else None) or f"{_label(kind)} at {_hex(site)}"
        aliases = [symbol for symbol in obj.get("handle_symbols", []) if symbol != title]
        subtitle = " · ".join([_label(kind), *aliases, _hex(site)])
        objects[site] = _node(f"o-{site}", title, subtitle, kind, obj)
    view["tasks"] = list(tasks.values())
    view["objects"] = list(objects.values())
    for context in _rows(graph, "creation_contexts"):
        task = tasks.get(context["task_site"])
        obj = objects.get(context["object_site"])
        if task is None or obj is None:
            raise ValueError("Creation context references a missing task or object site")
        fields = dict(context, operation_site=context["object_site"], api=obj["details"].get("api"),
                      caller=obj["details"].get("caller"))
        view["links"].append(dict(task=task["id"], object=obj["id"], action="create", evidence="Creation call",
                                  category="direct", details=fields))
    operations = {row["site"]: row for row in _rows(graph, "operations")}
    for group in ("relationships", "unresolved"):
        for row in _rows(graph, group):
            task = tasks.get(row.get("task_site"))
            obj = objects.get(row.get("object_site"))
            target = tasks.get(row.get("evidence", {}).get("target_task_site"))
            reason = row.get("object_resolution", "unknown")
            if group == "unresolved" or not task or not (obj or target):
                category = "unresolved"
            else:
                category = "candidate" if reason.endswith("_candidate") else "direct"
            fields = dict(row)
            if row.get("operation_site") in operations:
                fields["operation_site_details"] = operations[row["operation_site"]]
            evidence = _label(reason)
            handle = row.get("evidence", {}).get("handle_resolution")
            if handle and not task and obj:
                evidence += " · " + _label(handle)
            view["links"].append(dict(task=task and task["id"], object=obj and obj["id"],
                                      targetTask=target and target["id"], action=row["operation"],
                                      evidence=evidence, category=category, details=fields))


def _dispatch(report, view):
    entries = {t["tcb"]: t for t in _rows(report, "observed_tasks")}
    starts = {t["tcb"]: t for t in _rows(report, "startup_candidates")}
    for tcb in dict.fromkeys([*entries, *starts]):
        reached = tcb in entries
        info = entries[tcb] if reached else starts[tcb]
        evidence = "Entry observed" if reached else "Startup candidate"
        view["tasks"].append(_node(f"t-{tcb}", info.get("name") or f"Task at {_hex(tcb)}",
                                   f"{evidence} · {_hex(tcb)}", "task", dict(info, evidence=evidence)))
    for tcb in report.get("unmatched_contexts", []):
        view["tasks"].append(_node(f"restore-{tcb}", f"Context at {_hex(tcb)}", "Unmatched restore", "unknown",
                                   dict(tcb=tcb, evidence="Restore without matching startup entry")))
    _metadata(view, {"Startup candidates": report.get("startup_candidate_count"),
                     "Confirmed task entries": report.get("confirmed_entry_count"),
                     "Validated restores": report.get("validated_restores"),
                     "Unverified returns": report.get("unverified_returns"),
                     "Dispatch limit": report.get("max_dispatches")})


def _observed(report, view):
    actors, objects = {}, {}

    def register(actor, *, target_only=False):
        kind = actor["kind"]
        if kind == "task":
            tcb = _integer(actor["tcb"], "TCB")
            generation = _integer(actor["generation"], "TCB generation")
            key = f"t-{tcb}-{generation}"
            name = actor.get("name") or f"Task at {_hex(tcb)}"
            subtitle = f"TCB {_hex(tcb)} · Generation {generation}"
            if target_only:
                kind, subtitle = "unknown", f"Notification destination · {subtitle}"
        elif kind == "exception":
            irq = _integer(actor["number"], "exception number")
            key, name, subtitle = f"irq-{irq}", f"Exception {irq}", "Exception context"
        elif kind == "startup":
            key, name, subtitle = "startup", "Startup", "Before scheduler start"
        else:
            raise ValueError(f"Unsupported actor kind {kind!r}")
        if key not in actors:
            actors[key] = _node(key, name, subtitle, kind, dict(actor))
        elif not target_only:
            # Names and priorities may change within a window. Keep all observed
            # priorities without changing an actor's identity.
            node = actors[key]
            if actor.get("priority") is not None:
                priorities = node["details"].setdefault("observed_priorities", [])
                for value in (node["details"].get("priority"), actor["priority"]):
                    if value is not None and value not in priorities:
                        priorities.append(value)
        return key

    for obj in _rows(report, "objects"):
        oid = _integer(obj["id"], "object ID")
        if oid in objects:
            raise ValueError(f"Duplicate observed object ID {oid}")
        kind = obj["kind"]
        objects[oid] = _node(f"o-{oid}", obj.get("name") or f"{_label(kind)} #{oid}",
                             f"Handle {_hex(obj['handle'])}", kind, obj)
        if obj.get("creator"):
            register(obj["creator"])
    view["objects"] = list(objects.values())

    sites_by_link = defaultdict(Counter)

    def call_sites(key):
        return [dict(api=api, caller=caller, site=pc, entries=count)
                for (api, caller, pc), count in sites_by_link[key].items()]

    missing = {}
    for row in [*_rows(report, "creations"), *_rows(report, "task_deletions")]:
        register(row["actor"])
    for use in _rows(report, "operations"):
        actor = register(use["actor"])
        site = (use["api"], use.get("caller"), use.get("site"))
        if "target_task_handle" in use:
            key = (actor, use["operation"], use.get("origin"),
                   use["target_task_handle"], use.get("target_task_generation"), use.get("notification_index"))
            sites_by_link[key][site] += 1
        for ref in _rows(use, "objects"):
            if ref.get("object") is not None:
                key = (actor, use["operation"], use.get("origin"), ref.get("role"), ref["object"])
                sites_by_link[key][site] += 1
                continue
            reason = ref.get("unresolved", "unknown_handle")
            key = (actor, use["operation"], site, ref.get("role"), ref.get("handle"), reason, use.get("origin"))
            if key not in missing:
                fields = {k: use[k] for k in ("api", "site", "caller", "origin") if k in use}
                fields.update(ref, entries=0, outcomes={})
                missing[key] = dict(task=actor, object=None, action=use["operation"], category="unresolved",
                                    evidence=_label(reason), details=fields)
            fields = missing[key]["details"]
            fields["entries"] += 1
            outcome = use.get("outcome", "unknown")
            fields["outcomes"][outcome] = fields["outcomes"].get(outcome, 0) + 1

    for edge in _rows(report, "edges"):
        obj = objects.get(edge["object"])
        if obj is None:
            raise ValueError("Observed edge references a missing object instance")
        actor = register(edge["actor"])
        key = (actor, edge["operation"], edge.get("origin"), edge.get("role"), edge["object"])
        fields = dict(edge, call_sites=call_sites(key))
        view["links"].append(dict(task=actor, object=obj["id"],
                                  action=edge["operation"], category="observed",
                                  evidence=_label(edge.get("origin", "observed")), details=fields))

    # Record every executing actor before adding destination-only handles.
    notifications = _rows(report, "notification_edges")
    for edge in notifications:
        register(edge["actor"])
    for edge in notifications:
        actor = register(edge["actor"])
        key = (actor, edge["operation"], edge.get("origin"), edge.get("target_tcb"),
               edge.get("target_generation"), edge.get("index"))
        target = None
        if edge.get("target_tcb") and edge.get("target_generation") is not None:
            target = register(dict(kind="task", tcb=edge["target_tcb"], generation=edge["target_generation"],
                                   name=edge.get("observed_target_name")), target_only=True)
        view["links"].append(dict(task=actor, object=None, targetTask=target,
                                  action=edge["operation"], category="observed" if target else "unresolved",
                                  evidence="Notification request" if target else "Unknown notification destination",
                                  details=dict(edge, call_sites=call_sites(key))))
    view["links"].extend(missing.values())
    view["tasks"] = sorted(actors.values(), key=lambda n: n["kind"] != "task")
    coverage = report.get("coverage", {})
    _metadata(view, {"API entries": report.get("api_entries"), "Event limit": report.get("max_events"),
                     "Unmatched returns": report.get("unmatched_returns"),
                     "Unresolved object arguments": report.get("unresolved_object_arguments"),
                     "Tick width (bits)": report.get("tick_width_bits"),
                     "Instrumented APIs": len(coverage["instrumented"]) if "instrumented" in coverage else None,
                     "Ambiguous API names": ", ".join(coverage.get("ambiguous", [])) or None,
                     "Actor identification": coverage.get("task_context"),
                     "Object identification": coverage.get("object_identity")})


def normalize_report(report, source_name):
    """Build a display model for a single report emitted by a FirmInspector command."""
    if not isinstance(report, dict) or report.get("tool") != "FirmInspector":
        raise ValueError("Expected a FirmInspector inspect, observe-workload or observe-tasks JSON report")
    if type(report.get("schema_version")) is not int or report["schema_version"] != 1:
        raise ValueError(f"Unsupported FirmInspector report schema {report.get('schema_version')!r}")
    formats = {None: "static", "observed_workload": "observed", "dynamic_task_observation": "dispatch"}
    mode = report.get("mode")
    if mode is not None and (not isinstance(mode, str) or mode not in formats):
        raise ValueError(f"Unsupported FirmInspector report mode {mode!r}")
    name = Path(source_name)
    title = Path(name.stem).stem if name.suffix.lower() == ".gz" else name.stem
    view = dict(title=title, mode=formats[mode], family="Unknown", status="unknown",
                tasks=[], objects=[], links=[], metadata=[], configuration={})
    try:
        if view["mode"] == "static":
            _static(report, view)
        else:
            view["status"] = report["status"]
            # The supported probe targets FreeRTOS. A failed preflight may have
            # been attempted on unrelated firmware.
            if view["status"] in ("completed_window", "partial_timeout"):
                view["family"] = "FreeRTOS"
            _metadata(view, {"Machine": report.get("machine"), "CPU": report.get("cpu"),
                             "SHA-256": report.get("input_sha256"), "Scope": report.get("scope"),
                             "Status detail": report.get("detail"), "Time limit (s)": report.get("timeout_seconds")})
            if view["mode"] == "observed":
                _observed(report, view)
            else:
                _dispatch(report, view)
        _metadata(view, {"FirmInspector version": report.get("tool_version")})
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"Malformed {view['mode']} report: {error}") from error
    return view
