"""Resolve executed API calls against constructor returns, in guest event order."""
from collections import defaultdict

from ..workload_apis import CREATORS, OPERATIONS, describe_creation, describe_operation


def summarize(events, call_site):
    live = {}
    objects, calls, entries = [], {}, {}
    children = defaultdict(dict)
    task_generations = defaultdict(lambda: 1)
    uses, creations, deletions = [], [], []
    for event in events:
        n = event["call"]
        if event["event"] == "task_delete":
            target = event.get("tcb")
            actor = dict(event["actor"])
            if actor["kind"] == "task":
                actor["generation"] = task_generations[actor["tcb"]]
            deletions.append(dict(call=n, actor=actor, target_tcb=target,
                                  target_generation=task_generations[target] if target else None))
            if target:
                task_generations[target] += 1
            continue
        if event["event"] == "return":
            call = calls[n]
            value = event["r0"]
            if call["api"] in CREATORS:
                call["outcome"] = "created" if value else "allocation_failed"
                if not value:
                    continue
                kind, attributes = describe_creation(call["api"], entries[n]["words"])
                spec = CREATORS[call["api"]]
                obj = children[n].get(value)
                if obj is None or obj is not live.get(value) or obj["family"] != spec.family:
                    prior = live.get(value)
                    if prior:
                        prior["lifetime_end"] = "address_reissued"
                    obj = dict(id=len(objects)+1, family=spec.family, handle=value, creation_calls=[],
                               lifetime_end=None)
                    objects.append(obj)
                    live[value] = obj
                obj.update(kind=kind, attributes=attributes, creator=call["actor"], creation_site=call["site"])
                obj["creation_calls"].append(n)
                call["object"] = obj["id"]
                parent = entries[n]["parent"]
                while parent is not None:
                    if calls[parent]["api"] in CREATORS:
                        children[parent][value] = obj
                    parent = entries[parent]["parent"]
            else:
                spec = OPERATIONS[call["api"]]
                call["outcome"] = "returned"
                if spec.result == "pass":
                    call["result"] = value
                    call["outcome"] = "passed" if value == 1 else "did_not_pass"
                elif spec.result == "bytes":
                    call["transferred_bytes"] = value
                elif spec.result == "handle":
                    call["returned_handle"] = value
                    result = live.get(value)
                    call["returned_object"] = result["id"] if result else None
            continue

        entries[n] = event
        actor = dict(event["actor"])
        if actor["kind"] == "task":
            actor["generation"] = task_generations[actor["tcb"]]
        api, words = event["api"], event["words"]
        call = dict(call=n, api=api, actor=actor, site=call_site(event), return_pc=event["lr"] & ~1,
                    parent_call=event["parent"], outcome="return_unobserved")
        calls[n] = call
        if api in CREATORS:
            call["object"] = None
            creations.append(call)
            continue
        spec = OPERATIONS[api]
        refs = []
        kind = None
        if spec.family == "task_notification":
            target = words[spec.handle_args[0]] if spec.handle_args else actor.get("tcb")
            if not target and spec.operation == "notify_clear":
                target = actor.get("tcb")
            call["target_task_handle"] = target
            call["target_task_generation"] = task_generations[target] if target else None
            call["notification_index"] = event.get("notification_index")
        else:
            for idx, role in zip(spec.handle_args, spec.roles):
                handle = words[idx]
                obj = live.get(handle)
                valid = obj is not None and obj["family"] == spec.family
                ref = dict(role=role, handle=handle, object=obj["id"] if valid else None)
                if not valid:
                    ref["unresolved"] = "no_matching_constructor_return" if not obj else "incompatible_family"
                elif kind is None:
                    kind = obj["kind"]
                refs.append(ref)
        call["objects"] = refs
        call["operation"], call["arguments"] = describe_operation(api, words, kind)
        if call["operation"] == "delete" and refs and refs[0]["object"] is not None:
            obj = live.pop(refs[0]["handle"])
            obj["lifetime_end"] = "delete_entered"
            obj["delete_call"] = n
        uses.append(call)

    actor_names = {(a["tcb"], a["generation"]): a["name"] for a in
                   (c["actor"] for c in (*calls.values(), *deletions)) if a["kind"] == "task"}
    grouped = {}
    notified = {}
    for use in uses:
        actor = use["actor"]
        who = (actor["kind"], actor.get("tcb"), actor.get("generation"), actor.get("number"))
        parent = calls.get(use["parent_call"])
        origin = "nested_api" if parent else "outermost_api"
        if use["api"] == "xQueueGenericReset" and use["arguments"].get("new_queue") == 1:
            # The kernel initializes a fresh queue before its creator can return
            # the handle. Bind only the reset inside that creator, using the
            # subsequently observed return and the actual initialized address.
            if parent and parent["api"] in CREATORS and parent["object"] is not None:
                obj = objects[parent["object"]-1]
                ref, = use["objects"]
                if obj["family"] == "queue" and obj["handle"] == ref["handle"]:
                    ref["object"] = obj["id"]
                    ref.pop("unresolved", None)
                    origin = "constructor_initialization"
        use["origin"] = origin
        if "target_task_handle" in use:
            target = (use["target_task_handle"], use["target_task_generation"], use["notification_index"])
            key = (who, target, use["operation"], origin)
            if key not in notified:
                notified[key] = dict(actor={k:v for k,v in actor.items() if k != "priority"},
                                     target_tcb=target[0], target_generation=target[1], index=target[2],
                                     observed_target_name=actor_names.get(target[:2]),
                                     operation=use["operation"], origin=origin, entries=0)
            notified[key]["entries"] += 1
        for ref in use["objects"]:
            oid = ref["object"]
            if oid is None:
                continue
            key = (who, oid, use["operation"], ref["role"], origin)
            if key not in grouped:
                grouped[key] = dict(actor={k:v for k,v in actor.items() if k != "priority"}, object=oid,
                                    operation=use["operation"], role=ref["role"], origin=origin, entries=0, outcomes={})
            edge = grouped[key]
            edge["entries"] += 1
            outcome = use["outcome"]
            edge["outcomes"][outcome] = edge["outcomes"].get(outcome, 0) + 1
    return dict(objects=objects, creations=creations, operations=uses, edges=list(grouped.values()),
                notification_edges=list(notified.values()), task_deletions=deletions,
                unresolved_object_arguments=sum(r["object"] is None for u in uses for r in u["objects"]),
                api_entries=sum(e["event"] != "return" for e in events),
                unmatched_returns=sum(c["outcome"] == "return_unobserved" for c in calls.values()))
