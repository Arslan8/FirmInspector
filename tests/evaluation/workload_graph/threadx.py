"""Check static object control blocks against the ThreadX registry at first dispatch."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import sys

from firminspector import inspect_firmware

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "census"))
from run import snapshot


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("builds", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--gdb", default="gdb-multiarch")
    p.add_argument("--qemu", default="qemu-system-arm")
    args = p.parse_args()

    def check(build):
        path = args.builds / build["image"]
        observed = snapshot(path, args.gdb, args.qemu, HERE.parent / "middleware/created.gdb.py")
        if not observed["complete"]:
            raise ValueError((path, observed))
        profile = inspect_firmware(path)
        objects = profile["workload"]["object_graph"]["objects"]
        fields = []
        for kind, items in observed["registries"].items():
            if kind == "thread":
                continue
            for item in items:
                found = [o for o in objects if o["kind"] == kind and o["storage_address"] == item["address"]]
                fields.append(dict(kind=kind, **item, matching_sites=sorted(o["site"] for o in found),
                                   matching_name=any(o["name"] == item["name"] for o in found)))
        return dict(app=build["app"], sha256=profile["input"]["sha256"], boundary_pc=observed["boundary_pc"],
                    unavailable=observed["unavailable"], objects=fields)

    builds = json.loads((args.builds / "builds.json").read_text())
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(check, [b for b in builds if b.get("image") and b["returncode"] == 0]))
    counts = Counter()
    for row in rows:
        for obj in row["objects"]:
            counts["live"] += 1
            counts["kind_and_storage_matched"] += bool(obj["matching_sites"])
            counts["also_matched_name"] += obj["matching_name"]
    report = json.dumps(dict(summary=counts, rows=rows), separators=(",", ":")).encode()
    args.output.write_bytes(gzip.compress(report, mtime=0))
    print(json.dumps(counts))


if __name__ == "__main__":
    main()
