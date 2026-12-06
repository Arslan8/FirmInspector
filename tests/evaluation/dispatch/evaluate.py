"""Score genuine stripped guest executions against an independent unstripped debugger census."""

import argparse
import gzip
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from firminspector.runtime_observation import observe_tasks

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "census"))
from run import snapshot  # noqa: E402 (reuse the independent census harness)


def score(row, original, args):
    with tempfile.TemporaryDirectory() as tmp:
        stripped = Path(tmp) / "anon.elf"
        subprocess.run(
            ["arm-none-eabi-strip", "--strip-all", "-o", stripped, original], check=True
        )
        actual = observe_tasks(
            stripped,
            qemu=args.qemu,
            gdb=args.gdb,
            max_dispatches=args.max_dispatches,
            timeout=args.timeout,
        )
    truth = snapshot(original, args.gdb, args.qemu, HERE / "oracle.gdb.py")

    def predicted(t):
        return (t["tcb"], t["entry"], t["priority"], t["name"])

    def expected(t):
        return (t["tcb"], t["entry"], t["current_priority"], t["name"])

    correct = {expected(t) for t in truth.get("tasks", [])}
    candidates = {predicted(t) for t in actual["startup_candidates"]}
    dispatched = {predicted(t) for t in actual["observed_tasks"]}
    metrics = dict(
        oracle=len(correct),
        startup_matched=len(correct & candidates),
        startup_extra=len(candidates - correct),
        confirmed_matched=len(dispatched & correct),
        confirmed_extra=len(dispatched - correct),
        shared_entry_tasks=len(correct) - len({t[1] for t in correct}),
    )
    return dict(
        app=row["app"],
        variant=row["opt"],
        kernel_tag=row.get("tag"),
        original_sha256=sha256(original.read_bytes()).hexdigest(),
        truth_complete=truth["complete"],
        truth_error=truth.get("error"),
        truth=truth.get("tasks", []),
        observation=actual,
        metrics=metrics if truth["complete"] else {},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "corpus", type=Path, help="directory containing freertos-builds.json"
    )
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--manifest",
        default="freertos-builds.json",
        help="manifest path relative to corpus",
    )
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--gdb", default="gdb-multiarch")
    p.add_argument("--qemu", default="qemu-system-arm")
    p.add_argument("--max-dispatches", type=int, default=64)
    p.add_argument("--timeout", type=float, default=20)
    a = p.parse_args()
    os.environ["FIRMINSPECTOR_LIST_ORACLE"] = str(
        HERE.parent / "census" / "read_lists.gdb.py"
    )
    rows = [r for r in json.loads((a.corpus / a.manifest).read_text()) if "elf" in r]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        cases = list(
            pool.map(lambda r: score(r, (a.corpus / r["elf"]).resolve(), a), rows)
        )
    keys = {k for r in cases for k in r["metrics"]}
    metrics = {k: sum(r["metrics"].get(k, 0) for r in cases) for k in sorted(keys)}
    summary = dict(
        inputs=len(rows),
        oracle_complete=sum(r["truth_complete"] for r in cases),
        completed_windows=sum(
            r["observation"]["status"] == "completed_window" for r in cases
        ),
        **metrics,
    )
    timer_row = next(
        (r for r in rows if r["app"] == "TimerDemo" and r["opt"] == "O2"), None
    )
    timer = None
    if timer_row:
        timer_case = next(
            r for r in cases if r["app"] == "TimerDemo" and r["variant"] == "O2"
        )
        timer = snapshot(
            (a.corpus / timer_row["elf"]).resolve(),
            a.gdb,
            a.qemu,
            HERE / "timer_callback.gdb.py",
        )
        if timer["complete"]:
            initial = timer_case["observation"]["startup_candidates"]
            timer["callback_reported_as_task"] = timer["callback_pc"] in {
                t["entry"] for t in initial
            }
            timer["owner_reported_as_task"] = timer["tcb"] in {
                t["tcb"] for t in initial
            }
    artifact = dict(
        summary=summary,
        timer_callback_control=timer,
        ground_truth="unstripped independent debugger capture, stack init argument and typed scheduler lists",
        gdb=subprocess.check_output([a.gdb, "--version"], text=True).splitlines()[0],
        qemu=subprocess.check_output([a.qemu, "--version"], text=True).splitlines()[0],
        input_policy="GNU strip --strip-all; observer GDB receives no firmware/symbol path",
        cases=cases,
    )
    payload = (
        json.dumps(artifact, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    a.output.write_bytes(
        gzip.compress(payload, mtime=0) if a.output.suffix == ".gz" else payload
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
