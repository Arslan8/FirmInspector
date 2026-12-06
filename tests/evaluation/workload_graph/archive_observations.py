"""Archive observed FreeRTOS object identities and relationships without guest binaries or event logs."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path


def compact(report):
    """Keep per-site counts and witnesses. A pending API request still counts as an attempted use."""
    keys = ("input_sha256", "tool_version", "machine", "cpu", "scope", "status", "detail",
            "max_events", "timeout_seconds", "tick_width_bits", "api_entries", "unmatched_returns",
            "unresolved_object_arguments", "objects", "edges", "notification_edges", "task_deletions")
    out = {k: report[k] for k in keys if k in report}
    out["creations"] = [{k: row[k] for k in ("call", "object", "api", "site", "return_pc", "parent_call",
                                             "actor", "outcome")} for row in report.get("creations", [])]
    out["coverage"] = report.get("coverage")
    sites = {}
    for row in report["operations"]:
        fields = {k: row[k] for k in ("site", "return_pc", "caller", "api", "operation", "origin",
                                      "actor", "objects", "target_task_handle", "target_task_generation",
                                      "notification_index") if k in row}
        key = json.dumps(fields, sort_keys=True, separators=(",", ":"))
        if key not in sites:
            sites[key] = dict(**fields, entries=0, outcomes={})
        site = sites[key]
        site["entries"] += 1
        outcome = row["outcome"]
        site["outcomes"][outcome] = site["outcomes"].get(outcome, 0) + 1
        if "transferred_bytes" in row:
            size = row["transferred_bytes"]
            site["bytes_transferred"] = site.get("bytes_transferred", 0) + size
            site["positive_byte_returns"] = site.get("positive_byte_returns", 0) + int(size > 0)
    out["use_sites"] = [sites[k] for k in sorted(sites)]
    return out


def aggregate(images):
    totals = Counter()
    by_kind, pairs_by_kind, from_isr_modes, unresolved_apis = Counter(), Counter(), Counter(), Counter()
    for image in images:
        objects = {obj["id"]: obj["kind"] for obj in image["objects"]}
        by_kind.update(objects.values())
        edges = image["edges"]
        task_edges = [edge for edge in edges if edge["actor"]["kind"] == "task" and edge["origin"] == "outermost_api"]
        pairs = {(e["actor"]["tcb"], e["actor"]["generation"], e["object"]) for e in task_edges}
        pairs_by_kind.update(objects[obj] for _, _, obj in pairs)
        totals.update(api_entries=image.get("api_entries", 0), created_instances=len(objects),
                      actor_object_action_role_edges=len(edges), outer_task_edges=len(task_edges),
                      outer_task_object_pairs=len(pairs), objects_with_outer_task_use=len({o for _, _, o in pairs}),
                      images_with_outer_task_use=int(bool(pairs)),
                      notification_edges=len(image.get("notification_edges", [])),
                      exception_edges=sum(e["actor"]["kind"] == "exception" for e in edges),
                      unmatched_returns=image.get("unmatched_returns", 0),
                      unresolved_object_arguments=image.get("unresolved_object_arguments", 0))
        for row in image["use_sites"]:
            if row["api"].endswith("FromISR"):
                from_isr_modes[row["actor"]["kind"]] += row["entries"]
            unresolved_apis[row["api"]] += row["entries"] * sum(ref["object"] is None for ref in row["objects"])
    return dict(images=len(images), statuses=dict(Counter(r["status"] for r in images)),
                **totals, instances_by_kind=dict(by_kind), outer_task_object_pairs_by_kind=dict(pairs_by_kind),
                from_isr_api_entries_by_context=dict(from_isr_modes),
                unresolved_arguments_by_api={k:v for k,v in unresolved_apis.items() if v})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path, help="output of observe.py")
    cli.add_argument("output", type=Path)
    cli.add_argument("--tick-hook", type=Path, help="separate report from tick_hook.py")
    args = cli.parse_args()
    index = json.loads((args.directory / "index.json").read_bytes())
    images = []
    for row in sorted(index["images"], key=lambda r: (r["variant"], r["app"])):
        with gzip.open(args.directory / row["report"], "rt") as f:
            source = json.load(f)
        if source["input_sha256"] != row["sha256"] or source["status"] != row["status"]:
            raise ValueError("index and raw observation disagree")
        images.append(dict(app=row["app"], variant=row["variant"], **compact(source)))
    archive = dict(format_version=1, observation_window={k:index[k] for k in ("max_events","timeout_seconds","jobs")},
                   summary=aggregate(images), images=images)
    if args.tick_hook:
        case = compact(json.loads(args.tick_hook.read_bytes()))
        archive["supplemental_tick_hook"] = dict(description="Upstream StreamBufferInterrupt demo with the "
                                                  "board tick hook calling its documented ISR sender", **case)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(archive, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with args.output.open("wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as z:
        z.write(raw)
    print(json.dumps(archive["summary"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
