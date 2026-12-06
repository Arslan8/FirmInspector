"""Score stripped Meshtastic release ELFs against GNU disassembly of their named twins."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

from firminspector import inspect_firmware


RELEASES = {
    "2.7.26.54e0d8d": "a734410efaf063fb82dd0bcc8ba4fd3c7825a02e216b598d3685215132816629",
    "2.8.3.65961e2": "cdfac913b773406bf5cc1c5191d10249fa2e7e4615023145fc5da15c92a54922",
}
TASK = {"xTaskCreate", "xTaskCreateStatic", "xTaskCreateAffinitySet", "xTaskCreateStaticAffinitySet"}
RAW_SEM = {"xQueueCreateMutex", "xQueueCreateMutexStatic", "xQueueCreateCountingSemaphore",
           "xQueueCreateCountingSemaphoreStatic"}
QUEUE = {"xQueueGenericCreate", "xQueueGenericCreateStatic"}
TRANSFER = re.compile(r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{4}\s+)+"
                      r"(?:bl|b|b\.n|b\.w)\s+([0-9a-f]+)\s+<([^>]+)>")
LABEL = re.compile(r"^[0-9a-f]+ <([^>]+)>:")


def named_calls(path):
    """The public-API target address and call PC are independently readable by objdump."""
    out = subprocess.check_output(["arm-none-eabi-objdump", "-d", path], text=True)
    caller = None
    calls = {}
    for line in out.splitlines():
        label = LABEL.match(line)
        if label:
            caller = label[1]
        transfer = TRANSFER.match(line)
        if transfer and caller not in TASK | RAW_SEM | QUEUE:
            pc, name = int(transfer[1], 16), transfer[3]
            if name in TASK | RAW_SEM | QUEUE:
                calls[pc] = (int(transfer[2], 16), name)
    return calls


def measure(job):
    release, archive, member = job
    with tempfile.TemporaryDirectory() as d, ZipFile(archive) as z:
        p = Path(d) / "named.elf"
        p.write_bytes(z.read(member))
        stripped = p.with_name("input.elf")
        subprocess.run(["arm-none-eabi-strip", "--strip-all", "-o", stripped, p], check=True)
        out = inspect_firmware(stripped, use_dwarf=False)
        truth = named_calls(p)
        objects = out["workload"]
        predicted = {t["site"]: t["target"] for t in objects["tasks"]}
        expected = {pc: addr for pc, (addr, name) in truth.items() if name in TASK}
        true = {pc for pc, addr in predicted.items() if expected.get(pc) == addr}
        sems = {s["site"]: s["target"] for s in objects["semaphores"]}
        # A generic FreeRTOS queue API may construct a semaphore or an ordinary
        # queue. Objdump alone validates that call target, not the queue type.
        wrong_sem_targets = [pc for pc, addr in sems.items()
                             if pc not in truth or truth[pc][0] != addr or truth[pc][1] not in RAW_SEM | QUEUE]
        return dict(release=release, member=member, original_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                    input_sha256=out["input"]["sha256"], family=out["rtos"]["family"],
                    counts=dict(images=1, family_correct=int(out["rtos"]["family"] == "FreeRTOS"),
                                verified_task_sites=len(true), reference_task_sites=len(expected),
                                incorrect_task_sites=len(predicted)-len(true),
                                reported_sem_sites=len(sems), incorrect_sem_targets=len(wrong_sem_targets)),
                    reference_task_sites=expected, reported_task_sites=predicted,
                    unverified_sem_sites=wrong_sem_targets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+", help="pinned upstream release ZIP files")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    jobs = []
    for archive in args.archives:
        release = archive.stem.removeprefix("debug-elfs-nrf52840-")
        with archive.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != RELEASES.get(release):
                raise ValueError(f"unrecognized release or checksum: {archive}")
        with ZipFile(archive) as z:
            jobs.extend((release, archive, member) for member in sorted(z.namelist()) if member.endswith(".elf"))
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(measure, jobs))
    by_release = {}
    for release in {r["release"] for r in rows}:
        by_release[release] = dict(sum((Counter(r["counts"]) for r in rows if r["release"] == release), Counter()))
    doc = dict(summary=by_release, rows=rows)
    args.output.write_bytes(gzip.compress(json.dumps(doc, sort_keys=True).encode(), mtime=0))
    print(json.dumps(by_release, sort_keys=True))


if __name__ == "__main__":
    main()
