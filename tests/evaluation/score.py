"""Score independent project, compiler and runtime truths with fixed denominators."""

import argparse
from collections import Counter, defaultdict
import csv
import json
import re
import subprocess
from pathlib import Path
from zephyr_truth import integer

ZEPHYR_KEYS = (
    "NUM_COOP_PRIORITIES NUM_PREEMPT_PRIORITIES NUM_METAIRQ_PRIORITIES "
    "SYS_CLOCK_TICKS_PER_SEC SYS_CLOCK_HW_CYCLES_PER_SEC MAIN_STACK_SIZE ISR_STACK_SIZE "
    "IDLE_STACK_SIZE SYSTEM_WORKQUEUE_STACK_SIZE SYSTEM_WORKQUEUE_PRIORITY MAX_THREAD_BYTES "
    "THREAD_MAX_NAME_LEN MP_MAX_NUM_CPUS HEAP_MEM_POOL_SIZE TIMESLICE_SIZE NUM_IRQS MAIN_THREAD_PRIORITY "
    "SMP MULTITHREADING THREAD_NAME THREAD_MONITOR TIMESLICING POLL TIMEOUT_64BIT USERSPACE TICKLESS_KERNEL"
).split()
ZEPHYR_KEYS = {"CONFIG_" + k for k in ZEPHYR_KEYS}
FREE_KEYS = (
    "configSUPPORT_DYNAMIC_ALLOCATION configSUPPORT_STATIC_ALLOCATION configUSE_TIMERS "
    "configUSE_MUTEXES configUSE_RECURSIVE_MUTEXES configUSE_COUNTING_SEMAPHORES "
    "configUSE_QUEUE_SETS configMAX_PRIORITIES configMAX_TASK_NAME_LEN"
).split()


def read(p):
    return json.loads(p.read_bytes())


def config_zephyr(path):
    rows = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r"(CONFIG_\w+)=(y|n|-?(?:0x[\da-fA-F]+|\d+))", line)
        if m and m[1] in ZEPHYR_KEYS:
            rows[m[1]] = (
                {"y": 1, "n": 0}.get(m[2]) if m[2] in ("y", "n") else int(m[2], 0)
            )
        m = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
        if m and m[1] in ZEPHYR_KEYS:
            rows[m[1]] = 0
    return rows


def config_freertos(fr, config_dir):
    args = [
        "arm-none-eabi-gcc",
        "-E",
        "-dM",
        "-mcpu=cortex-m3",
        "-mthumb",
        "-I" + str(config_dir),
        "-I" + str(fr / "FreeRTOS/Source/include"),
        "-I" + str(fr / "FreeRTOS/Source/portable/GCC/ARM_CM3"),
        "-include",
        "FreeRTOS.h",
        "-xc",
        "/dev/null",
    ]
    raw = subprocess.check_output(args, text=True)
    macros = dict(re.findall(r"^#define (\w+) (.*)$", raw, re.M))

    def number(k):
        x = re.sub(r"\(\s*(?:size_t|unsigned short|unsigned long)\s*\)", "", macros[k])
        n = integer(x)
        assert n is not None, (k, macros[k])
        return n

    out = {k: number(k) for k in FREE_KEYS}
    out["tick_width_bits"] = int(
        re.fullmatch(
            r"TICK_TYPE_WIDTH_(16|32|64)_BITS", macros["configTICK_TYPE_WIDTH_IN_BITS"]
        )[1]
    )
    out["heap_storage_bytes"] = number("configTOTAL_HEAP_SIZE")
    return out


def compare(truth, got):
    return "missing" if got is None else "correct" if truth == got else "wrong"


def summarize(records, keys):
    out = {}
    for r in records:
        group = "/".join(str(r[k]) for k in keys)
        row = out.setdefault(group, Counter())
        row[r["result"]] += 1
        row["total"] += 1
    return out


def complete_workloads(facts, runs):
    """Count an image only if it has independently scored workload fields."""
    by_image = defaultdict(list)
    for row in facts:
        if row["metric"].startswith(("init_", "static_")):
            by_image[row["id"], row["mode"]].append(row)
    counts = defaultdict(Counter)
    for run in runs:
        fields = by_image.get((run["id"], run["mode"]))
        if not fields:
            continue
        group = (fields[0]["family"], run["mode"], run.get("dwarf"))
        counts[group]["images"] += 1
        counts[group]["complete"] += all(row["result"] == "correct" for row in fields)
    return [dict(family=family, mode=mode, dwarf=dwarf, **counts[family, mode, dwarf])
            for family, mode, dwarf in sorted(counts, key=lambda k: (k[0], k[1], str(k[2])))]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("campaign", "work", "freertos", "out"):
        p.add_argument("--" + flag, required=True, type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    imgs = {r["id"]: r for r in read(a.campaign / "inventory.json")}
    runs = [
        json.loads(line)
        for line in (a.campaign / "runs.jsonl").read_text().splitlines()
    ]
    dynamic = {(r["name"], r["opt"]): r for r in read(a.work / "init-truth.json")}
    static = {str(a.work / r["elf"]): r for r in read(a.work / "zephyr-truth.json")}
    refs = {}
    raw = []
    for r in imgs.values():
        path = Path(r["path"])
        ref = None
        if r["group"] in ("trebuchet", "freertos-upstream", "configuration-controls"):
            variant = r.get("variant", "O0")
            ref = config_freertos(a.freertos, a.work / "freertos-build" / variant)
        elif r["group"] == "zephyr-upstream":
            ref = config_zephyr(path.with_name(".config"))
        elif r["group"] == "vendor-release" and path.with_suffix(".config").exists():
            ref = config_zephyr(path.with_suffix(".config"))
        refs[r["id"]] = ref
    unique = set()
    for run in runs:
        img = imgs[run["id"]]
        token = (img["id"], run["mode"])
        assert token not in unique
        unique.add(token)
        run_ok = run["status"] == "completed"
        report = (
            read(
                a.campaign
                / "reports"
                / (img["sha256"][:16] + "-" + run["mode"] + ".json")
            )
            if run_ok
            else {}
        )
        fam = report.get("rtos", {}).get("family")
        wk = report.get("workload", {})
        config = report.get("configuration", {})

        def put(metric, key, truth, pred=None, *, result=None):
            if not run_ok:
                result = "error"
            raw.append(
                dict(
                    id=img["id"],
                    group=img["group"],
                    family=img["family"],
                    mode=run["mode"],
                    metric=metric,
                    key=key,
                    truth=truth,
                    prediction=pred,
                    result=result or compare(truth, pred),
                )
            )

        if img["family"] is None:
            put("bare_metal_abstention", "family", True, fam is None)
        else:
            put("family", "family", img["family"], fam)
        if refs[img["id"]] is not None:
            for k, v in refs[img["id"]].items():
                put("configuration", k, v, config.get(k, {}).get("value"))
        profile = dynamic.get((img["app"], img.get("variant")))
        if profile:
            assert profile["complete"]
            keyed = defaultdict(set)
            for call in profile["calls"]:
                if not call["from_application"] or call["kind"] == "ordinary_queue":
                    continue
                group = "task" if call["kind"] == "task" else "semaphore"
                site = call["site"]
                keyed[group, site, "site"].add(True)
                if group == "task":
                    keyed[group, site, "name"].add(call["name"])
                    keyed[group, site, "priority"].add(call["priority"])
                else:
                    keyed[group, site, "kind"].add(call["kind"])
            for (group, site, field), values in keyed.items():
                # One site can generate many instances. Score only unambiguous
                # fields. Site recovery itself remains in the denominator.
                if len(values) != 1:
                    continue
                matches = [
                    x
                    for x in wk.get(group + "s", [])
                    if x["site"] == site and x.get("origin") != "static_descriptor"
                ]
                pred = (
                    (True if matches else None)
                    if field == "site"
                    else (matches[0].get(field) if len(matches) == 1 else None)
                )
                put("init_" + group + "_" + field, hex(site), next(iter(values)), pred)
            # Positive dynamic witness; post-boundary and unexecuted sites cannot
            # be classified as false positives from this trace.
        profile = static.get(img["path"])
        if profile:
            for decl in profile["declarations"]:
                sg = decl["kind"]
                site = decl["site"]
                matched = next(
                    (
                        x
                        for x in wk.get(sg + "s", [])
                        if x["site"] == site and x.get("origin") == "static_descriptor"
                    ),
                    {},
                )
                put(
                    "static_" + sg + "_site", hex(site), True, True if matched else None
                )
                for k in (
                    ("priority", "entry")
                    if sg == "task"
                    else ("initial_count", "limit")
                ):
                    if decl[k] is not None:
                        put(
                            "static_" + sg + "_" + k, hex(site), decl[k], matched.get(k)
                        )
    # Retain the actual denominator and each correct, wrong, missing or error
    # decision including physical PC, true value, and returned value.
    fields = list(raw[0])
    dest = a.out / "facts.csv"
    with dest.open("w") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(raw)
    summary = dict(
        images=len(imgs),
        app_groups=len({(r["family"], r["app"]) for r in imgs.values()}),
        inspected=len(runs),
        runs_by_status=dict(Counter(r["status"] for r in runs)),
        metrics=summarize(raw, ("metric", "mode")),
        families=summarize(
            [r for r in raw if r["metric"] == "family"], ("family", "mode")
        ),
        config_by_family=summarize(
            [r for r in raw if r["metric"] == "configuration"], ("family", "mode")
        ),
        config_by_key=summarize(
            [r for r in raw if r["metric"] == "configuration"], ("key", "mode")
        ),
        family_by_cohort=summarize(
            [r for r in raw if r["metric"] == "family"], ("group", "mode")
        ),
        distinct_images_by_cohort=dict(Counter(r["group"] for r in imgs.values())),
        task_by_cohort=summarize(
            [r for r in raw if r["metric"].startswith(("init_", "static_"))],
            ("group", "metric", "mode"),
        ),
        complete_workloads=complete_workloads(raw, runs),
    )
    (a.out / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n"
    )
    portable = [{k: v for k, v in r.items() if k != "path"} for r in imgs.values()]
    (a.out / "corpus.json").write_text(json.dumps(portable, indent=2) + "\n")
    with (a.out / "runs.csv").open("w") as f:
        keys = sorted(set().union(*(r.keys() for r in runs)))
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(sorted(runs, key=lambda r: (r["id"], r["mode"])))
    (a.out / "config-truth.json").write_text(
        json.dumps(
            {k: v for k, v in refs.items() if v is not None}, sort_keys=True, indent=2
        )
        + "\n"
    )
    print(
        json.dumps(
            {
                k: v
                for k, v in summary.items()
                if k in ("inspected", "images", "app_groups", "runs_by_status")
            }
        )
    )


if __name__ == "__main__":
    main()
