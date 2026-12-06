"""Run bounded, typed FreeRTOS object observation on the original source-built corpus."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path

from firminspector.object_observation import observe_workload


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path, help="directory containing freertos-builds.json and its ELFs")
    p.add_argument("out", type=Path)
    p.add_argument("--gdb", default="gdb-multiarch")
    p.add_argument("--qemu", default="qemu-system-arm")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--max-events", type=int, default=256)
    p.add_argument("--timeout", type=float, default=12.0)
    args = p.parse_args()
    rows = [r for r in json.loads((args.work / "freertos-builds.json").read_text()) if r.get("returncode") == 0]
    args.out.mkdir(parents=True, exist_ok=True)

    def run(row):
        report = observe_workload(args.work / row["elf"], qemu=args.qemu, gdb=args.gdb,
                                  max_events=args.max_events, timeout=args.timeout)
        if report["input_sha256"] != row["sha256"]:
            raise ValueError(f"input digest differs for {row['elf']}")
        filename = row["opt"] + "-" + row["app"] + ".json.gz"
        with gzip.open(args.out / filename, "wt") as f:
            json.dump(report, f, separators=(",", ":"))
        return dict(app=row["app"], variant=row["opt"], sha256=row["sha256"], report=filename,
                    status=report["status"], detail=report.get("detail"), api_entries=report.get("api_entries", 0),
                    objects=len(report["objects"]), edges=len(report["edges"]),
                    notifications=len(report.get("notification_edges", [])),
                    unresolved_object_arguments=report.get("unresolved_object_arguments"),
                    unreturned_calls=report.get("unmatched_returns"))

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(run, rows))
    out = dict(max_events=args.max_events, timeout_seconds=args.timeout, jobs=args.jobs,
               statuses=dict(Counter(r["status"] for r in results)), images=results)
    (args.out / "index.json").write_text(json.dumps(out, indent=2) + "\n")
    print(out["statuses"])


if __name__ == "__main__":
    main()
