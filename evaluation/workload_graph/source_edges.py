"""Audit selected task-to-object relationships against manually reviewed, pinned application C.

Uses registration and operation source lines, independent GNU symbol addresses for task
entries and named control blocks, and constructor source lines for returned handles.
Duplicate machine code for a source call counts once. Two registrations of one entry
function remain two actors. This is an application-source oracle, not a runtime census.
"""
import argparse
from collections import defaultdict
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from firminspector import inspect_firmware


# Tuples are (registration line, entry symbol, operation line, action, resource kind,
# object). A named object is its control block symbol; an integer is its constructor line.
POLL = [(105, "vPolledQueueConsumer", 158, "messages_waiting", "queue", 92),
        (105, "vPolledQueueConsumer", 160, "receive", "queue", 92),
        (106, "vPolledQueueProducer", 121, "send", "queue", 92)]
MESSAGE = [(162, "prvNonBlockingReceiverTask", 532, "receive", "message_buffer", 161),
           (163, "prvNonBlockingSenderTask", 485, "send", "message_buffer", 161)]
STREAM = [(197, "prvNonBlockingReceiverTask", 631, "receive", "stream_buffer", 196),
          (198, "prvNonBlockingSenderTask", 597, "send", "stream_buffer", 196)]
THREADX = [(84, "thread_0_entry", 195, "set_flags", "event_flags", "event_flags_0"),
           (95, "thread_1_entry", 218, "send", "queue", "queue_0"),
           (102, "thread_2_entry", 244, "receive", "queue", "queue_0"),
           (127, "thread_5_entry", 309, "get_flags", "event_flags", "event_flags_0")]
for registration in (111, 118):
    for line, action in ((275, "take"), (285, "give")):
        THREADX.append((registration, "thread_3_and_4_entry", line, action, "semaphore", "semaphore_0"))
for registration in (135, 142):
    for line, action in ((337, "acquire"), (346, "acquire"), (356, "release"), (364, "release")):
        THREADX.append((registration, "thread_6_and_7_entry", line, action, "mutex", "mutex_0"))
ZEPHYR = [(104, "thread_a_entry_point", 45, "take", "binary", "thread_a_sem"),
          (104, "thread_a_entry_point", 66, "give", "binary", "thread_b_sem"),
          (97, "thread_b_entry_point", 45, "take", "binary", "thread_b_sem"),
          (97, "thread_b_entry_point", 66, "give", "binary", "thread_a_sem")]

# Reject edited or unrelated source with coincidentally similar line numbers.
CASES = {
    "PollQ": (POLL, "2a14122ac31985ea936022af4978f5229b3e75ed285933a3fd8fab0f67b1d265"),
    "MessageBufferDemo": (MESSAGE, "d34d99b0f2550f2c69d2c01df3bd730090ab65877d11d7c60c1739a31c0eeb01"),
    "StreamBufferDemo": (STREAM, "130b462cccffb81ee354fe8386cebc9922552cee3f3c2ee385fa274e5f6e88be"),
    "sample_threadx": (THREADX, "3f64d61182d244a35fe82eb65d7cc271fcbfc167789561e7fa3d2c25a3039b6f"),
    "synchronization": (ZEPHYR, "a40f724cce19bb4cdc663e2f0e3df7bc61e73e4221311fc837b6384677397749"),
}


def check(app, source, original, image):
    reference, digest = CASES[app]
    if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        raise ValueError(f"unexpected source digest: {source}")
    if app == "synchronization":
        source_suffix = "samples/synchronization/src/main.c"
    elif app == "sample_threadx":
        source_suffix = "ports/cortex_m3/gnu/example_build/sample_threadx.c"
    else:
        source_suffix = f"Demo/Common/Minimal/{source.name}"
    nm = subprocess.check_output(["arm-none-eabi-nm", "-an", original], text=True)
    symbols = defaultdict(set)
    for row in nm.splitlines():
        if match := re.fullmatch(r"([\da-f]+) [A-Za-z] (\S+)", row):
            symbols[match[2]].add(int(match[1], 16))
    address_names = {}
    for symbol in {r[1] for r in reference} | {r[-1] for r in reference if isinstance(r[-1], str)}:
        if len(symbols[symbol]) != 1:
            raise ValueError(f"{original}: missing or ambiguous oracle symbol {symbol}")
        address_names[next(iter(symbols[symbol]))] = symbol

    @lru_cache(None)
    def source_line(pc):
        if pc is None:
            return None
        frames = subprocess.check_output(["arm-none-eabi-addr2line", "-i", "-e", original, hex(pc)], text=True)
        for frame in frames.splitlines():
            match = re.match(r"(.+):(\d+)(?: \(discriminator \d+\))?$", frame)
            if match and Path(match[1]).match(source_suffix):
                return int(match[2])
        return None

    graph = inspect_firmware(image)["workload"]["object_graph"]
    objects = {obj["site"]: obj for obj in graph["objects"]}
    registrations = {row[0] for row in reference}
    observed = defaultdict(set)
    for edge in graph["relationships"]:
        line = source_line(edge["task_site"])
        if line not in registrations:
            continue
        obj = objects.get(edge["object_site"])
        if obj is None:
            continue
        entry = edge["task_entry"]
        actor = address_names.get(entry, f"entry@{entry:#x}" if entry is not None else "unknown_entry")
        storage = obj.get("storage_address")
        resource = address_names.get(storage) or source_line(obj["site"]) or f"site@{obj['site']:#x}"
        use = source_line(edge["operation_site"]) or f"site@{edge['operation_site']:#x}"
        key = (line, actor, use, edge["operation"], obj["kind"], resource)
        observed[key].add(edge["object_resolution"])
    evidence = [{"source_edge": key, "evidence": sorted(observed.get(key, ()))} for key in reference]
    extra = [{"source_edge": key, "evidence": sorted(vals)}
             for key, vals in observed.items() if key not in reference]
    return dict(sha256=hashlib.sha256(image.read_bytes()).hexdigest(), expected=len(reference),
                matched=sum(bool(row["evidence"]) for row in evidence),
                matched_only_as_candidate=sum(bool(row["evidence"]) and all(v.endswith("_candidate")
                                              for v in row["evidence"]) for row in evidence),
                extra=len(extra), reference=evidence, unexpected=extra)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("corpus", type=Path, help="build_zephyr, FreeRTOS and ThreadX evaluation workspace")
    p.add_argument("freertos", type=Path, help="FreeRTOS distribution with FreeRTOS/Demo/Common/Minimal")
    p.add_argument("output", type=Path)
    p.add_argument("--require-complete", action="store_true", help="fail if any original-ELF comparison differs")
    args = p.parse_args()
    work = args.corpus
    jobs = [(app, opt, args.freertos / f"FreeRTOS/Demo/Common/Minimal/{app}.c",
             work / f"freertos-build/{opt}/{app}/app.elf")
            for app in ("PollQ", "MessageBufferDemo", "StreamBufferDemo") for opt in ("O0", "O2")]
    jobs += [("sample_threadx", "CM3", work / "threadx-extra/ports/cortex_m3/gnu/example_build/sample_threadx.c",
              work / "threadx-holdout/sample_threadx.elf")]
    jobs += [("synchronization", board, work / "zephyr/samples/synchronization/src/main.c",
              work / f"zephyr-build/synchronization_{board}/zephyr/zephyr.elf")
             for board in ("mps2-an385", "qemu_cortex_m3")]
    output = []
    with tempfile.TemporaryDirectory() as tmp:
        stripped = Path(tmp) / "stripped.elf"
        for app, variant, source, original in jobs:
            subprocess.run(["arm-none-eabi-strip", "--strip-all", "-o", stripped, original], check=True)
            modes = {key: check(app, source, original, image) for key, image in
                     (("original", original), ("stripped", stripped))}
            output.append(dict(app=app, variant=variant, source=source.name, source_sha256=CASES[app][1], modes=modes))
    fields = ("expected", "matched", "matched_only_as_candidate", "extra")
    summary = {key: {field: sum(row["modes"][key][field] for row in output) for field in fields}
               for key in ("original", "stripped")}
    report = (json.dumps(dict(summary=summary, images=output), indent=2) + "\n").encode()
    args.output.write_bytes(gzip.compress(report, mtime=0) if args.output.suffix == ".gz" else report)
    print(json.dumps(summary))
    original = summary["original"]
    if args.require_complete and (original["matched"] != original["expected"] or original["extra"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
