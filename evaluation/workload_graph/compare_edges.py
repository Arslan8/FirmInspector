"""Compare linked task/object associations to bounded, separately executed FreeRTOS witnesses."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from firminspector import inspect_firmware


def witnesses(run):
    objects = {o["id"]: o for o in run["objects"]}
    operations = run["use_sites"] if "use_sites" in run else run["operations"]
    actors = defaultdict(set)
    for op in operations:
        a = op["actor"]
        if a["kind"] == "task":
            actors[a["name"]].add((a["tcb"], a["generation"]))
    distinct, excluded = set(), Counter()
    for op in operations:
        actor = op["actor"]
        occurrences = op.get("entries", 1)
        if actor["kind"] != "task" or op["origin"] != "outermost_api":
            excluded["startup_irq_or_nested_call_entries"] += occurrences
            continue
        if not op["objects"]:
            excluded["no_object_operand_entries"] += occurrences
        for operand in op["objects"]:
            obj = objects.get(operand["object"])
            if not actor["name"] or len(actors[actor["name"]]) != 1:
                excluded["ambiguous_actor_operands"] += occurrences
            elif obj is None:
                excluded["unresolved_runtime_handle_operands"] += occurrences
            elif op["site"] is None or obj["creation_site"] is None:
                excluded["no_direct_call_pc_operands"] += occurrences
            else:
                distinct.add((actor["name"], op["site"], op["operation"], operand["role"],
                              obj["creation_site"], obj["kind"]))
    return sorted(distinct), dict(excluded)


def compare(w, observed, task_name_bytes):
    # FreeRTOS copies at most sizeof(TCB.pcTaskName)-1 bytes at registration.
    # Obtain the width from the matching intact oracle ELF for both comparisons.
    def tcb_name(name):
        if name is None or task_name_bytes is None:
            return name
        return name.encode("utf-8")[:task_name_bytes - 1].decode("utf-8", "replace")

    graph = w["object_graph"]
    objects = {o["site"]: o for o in graph["objects"]}
    sites = {o["site"] for o in graph["operations"]}
    actors = defaultdict(set)
    for t in w["tasks"]:
        actors[tcb_name(t.get("name"))].add(t["site"])
    evidence = defaultdict(set)
    linked_creators = defaultdict(set)
    unresolved = defaultdict(set)
    for r in graph["relationships"]:
        o = objects.get(r["object_site"])
        if o:
            key = (tcb_name(r["task_name"]), r["operation_site"], r["operation"], r["role"], o["site"], o["kind"])
            evidence[key].add(r["object_resolution"])
            linked_creators[key[0], key[1], key[3]].add(o["site"])
    for r in graph["unresolved"]:
        unresolved[tcb_name(r["task_name"]), r["operation_site"], r.get("role")].add(r["object_resolution"])
    result = []
    for key in observed:
        actor, pc, action, role, ctor, kind = key
        at_use = (actor, pc, role)
        if pc not in sites:
            status = "missing_operation_site"
        elif ctor not in objects:
            status = "missing_creation_site"
        elif not actors[actor]:
            status = "missing_task_name"
        elif len(actors[actor]) != 1:
            status = "ambiguous_task_name"
        elif key in evidence:
            status = "matched_candidate" if all(x.endswith("_candidate") for x in evidence[key]) else "matched"
        elif ctor in linked_creators[at_use]:
            status = "linked_creator_kind_or_action_differs"
        elif unresolved[at_use]:
            status = "unresolved_task_object_relationship"
        elif linked_creators[at_use]:
            status = "only_other_creators_linked_at_use"
        else:
            status = "unresolved_task_object_relationship"
        result.append(dict(task=actor, use_pc=pc, operation=action, role=role, creation_pc=ctor, kind=kind,
                           status=status, evidence=sorted(evidence.get(key, ())),
                           linked_creators_at_use=sorted(linked_creators[at_use]),
                           unresolved_reasons_at_use=sorted(unresolved[at_use])))
    return result


def task_uses(items):
    # A task can reach multiple instruction sites performing the same action
    # on a resource. Count its caller/constructor association just once.
    groups = defaultdict(set)
    for row in items:
        key = (row["task"], row["operation"], row["role"], row["creation_pc"], row["kind"])
        groups[key].add(row["status"])
    counts = Counter()
    for statuses in groups.values():
        counts["observed"] += 1
        if "matched" in statuses:
            counts["matched"] += 1
        elif "matched_candidate" in statuses:
            counts["matched_candidate"] += 1
    return dict(counts)


def check(job):
    path, label, observation, expected_hash = job
    if isinstance(observation, Path):
        with gzip.open(observation, "rt") as f:
            run = json.load(f)
    else:
        run = observation
    if run["input_sha256"] != expected_hash or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise ValueError(f"mismatched observed firmware: {path}")
    if run["status"] not in ("completed_window", "partial_timeout", "unsupported"):
        raise ValueError(f"{path}: invalid observation: {run['status']}: {run.get('detail')}")
    truth, exclusions = witnesses(run)
    modes = {}
    task_name_bytes = None
    with tempfile.TemporaryDirectory() as temp:
        stripped = Path(temp) / "stripped.elf"
        subprocess.run(["arm-none-eabi-strip", "--strip-all", "-o", stripped, path], check=True)
        for mode, image in (("original", path), ("stripped", stripped)):
            inspection = inspect_firmware(image)
            if mode == "original":
                bound = inspection["configuration"].get("configMAX_TASK_NAME_LEN", {})
                if bound.get("evidence", {}).get("kind") == "dwarf_array_bound" and bound["value"] > 0:
                    task_name_bytes = bound["value"]
            items = compare(inspection["workload"], truth, task_name_bytes)
            modes[mode] = dict(input_sha256=inspection["input"]["sha256"],
                               counts=dict(Counter(x["status"] for x in items)), witnesses=items,
                               task_uses=task_uses(items))
    return dict(image=label, sha256=expected_hash, window=run["status"],
                tcb_name_bytes=task_name_bytes, exclusions=exclusions, modes=modes)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("corpus", type=Path)
    p.add_argument("observations", type=Path, help="compact observations.json.gz or raw observer output directory")
    p.add_argument("output", type=Path)
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    cases = json.loads((args.corpus / "freertos-builds.json").read_text())
    archived = None
    if args.observations.is_file():
        with gzip.open(args.observations, "rt") as f:
            archive = json.load(f)
        if archive["format_version"] != 1:
            raise ValueError("unsupported observations archive version")
        archived = {(r["variant"], r["app"]): r for r in archive["images"]}
        if len(archived) != len(archive["images"]):
            raise ValueError("duplicate corpus image in observations archive")
    jobs = []
    for r in cases:
        if r.get("returncode") == 0:
            label = r["opt"] + "-" + r["app"] + ".json.gz"
            observations = args.observations / label if archived is None else archived[r["opt"], r["app"]]
            jobs.append((args.corpus / r["elf"], label, observations, r["sha256"]))
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(check, jobs))
    summary = {mode: dict(sum((Counter(row["modes"][mode]["counts"]) for row in results), Counter()))
               for mode in ("original", "stripped")}
    uses = {mode: dict(sum((Counter(row["modes"][mode]["task_uses"]) for row in results), Counter()))
            for mode in summary}
    report = dict(summary=summary, task_uses=uses, windows=dict(Counter(r["window"] for r in results)), images=results)
    args.output.write_bytes(gzip.compress(json.dumps(report, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
