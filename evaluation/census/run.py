"""Census task control blocks on stock QEMU at the FreeRTOS port-start boundary."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from firminspector import inspect_firmware


def snapshot(path, debugger, emulator, reader=None):
    with tempfile.TemporaryDirectory(prefix="fi-census-") as temp:
        temp = Path(temp)
        sock = temp / "gdb"
        result = temp / "result.json"
        script = (reader or Path(__file__).with_name("read_lists.gdb.py")).resolve()
        argv = [emulator, "-M", "mps2-an385", "-cpu", "cortex-m3", "-kernel", str(path),
                "-display", "none", "-serial", "none", "-monitor", "none", "-S",
                "-gdb", f"unix:{sock},server=on,wait=off"]
        proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(250):
                if sock.exists() or proc.poll() is not None:
                    break
                time.sleep(.01)
            run = subprocess.run([debugger, "-nx", "-q", "-batch", str(path), "-ex", "set pagination off",
                                  "-ex", "set confirm off", "-ex", f"target remote {sock}",
                                  "-ex", f"source {script}", "-ex", "disconnect"],
                                 capture_output=True, text=True, timeout=25,
                                 env=dict(os.environ, FIRMINSPECTOR_CENSUS_FILE=str(result)))
            if run.returncode != 0 or not result.is_file():
                return dict(complete=False, error=(run.stderr + run.stdout)[-1200:])
            return json.loads(result.read_text())
        except subprocess.TimeoutExpired:
            return dict(complete=False, error="timeout reaching scheduler")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)


def measure(row, args):
    app, variant, path = row
    path = path.resolve()
    # Neither source/target labels nor debugger observations enter inference.
    inspection = inspect_firmware(path, use_dwarf=False)
    predicted = inspection["workload"]["tasks"]
    result = snapshot(path, args.gdb, args.qemu)
    report = dict(app=app, variant=variant, sha256=inspection["input"]["sha256"],
                  inferred_family=inspection["rtos"]["family"], snapshot=result,
                  predicted_sites=[{k:t.get(k) for k in ("site", "name", "priority")} for t in predicted])
    if result["complete"]:
        real = Counter((t["name"], t["current_priority"]) for t in result["tasks"]
                       if t["state_list"] != "xTasksWaitingTermination")
        known = Counter((t["name"][:result["task_name_bytes"]-1], t["priority"]) for t in predicted if t.get("name") and t.get("priority") is not None)
        report["comparison"] = dict(direct_creation_sites=len(predicted),
                                    complete_site_name_priorities=sum(known.values()), live_tasks=sum(real.values()),
                                    matched_name_priority_pairs=sum((real & known).values()),
                                    count_equal=(len(predicted) == sum(real.values())),
                                    exact_multiset=(len(predicted) == sum(known.values()) and real == known))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, help="Directory containing freertos-builds.json")
    parser.add_argument("--elf", type=Path, action="append", default=[])
    parser.add_argument("--gdb", default="gdb-multiarch")
    parser.add_argument("--qemu", default="qemu-system-arm")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    images = [(p.stem, "provided", p) for p in args.elf]
    if args.corpus:
        images.extend((r["app"], r["opt"], args.corpus/r["elf"])
                      for r in json.loads((args.corpus/"freertos-builds.json").read_text()) if "elf" in r)
    if not images:
        parser.error("provide --corpus or --elf")
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda item:measure(item, args), images))
    completed = [r for r in rows if r["snapshot"]["complete"]]
    aggregate = dict(images=len(rows), completed=len(completed),
                     matching_count=sum(r["comparison"]["count_equal"] for r in completed),
                     exact_multiset=sum(r["comparison"]["exact_multiset"] for r in completed),
                     reported_complete_name_priority_pairs=sum(r["comparison"]["complete_site_name_priorities"] for r in completed),
                     matched_name_priority_pairs=sum(r["comparison"]["matched_name_priority_pairs"] for r in completed),
                     summed_live_tasks=sum(r["comparison"]["live_tasks"] for r in completed))
    doc = dict(boundary="entry to xPortStartScheduler; all guest vCPUs halted; one Cortex-M3 CPU",
               inference="standalone inspect_firmware(use_dwarf=False), static sites; named linked ELF",
               validation="DWARF typed GDB traversal and kernel task-count invariant",
               cpu="cortex-m3", machine="mps2-an385", summary=aggregate, images=rows)
    args.output.write_text(json.dumps(doc,indent=2)+"\n")
    print(json.dumps(aggregate))
    if len(completed) != len(rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
