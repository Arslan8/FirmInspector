"""Measure argument recovery while holding the published RTOS and API identities fixed."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from firminspector.workload import analyze_workload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path, help="Regenerated main campaign inventory, including ELF paths")
    parser.add_argument("output", type=Path, help="Per-field CSV")
    options = parser.parse_args()
    results = Path(__file__).resolve().parents[1] / "results"
    with gzip.open(results / "reports.jsonl.gz", "rt") as stream:
        baseline = {(r["id"], r["mode"]): r["report"] for r in map(json.loads, stream)
                    if r["mode"] in ("symbols", "stripped")}
    truth = {(r["name"], r["opt"]): r["calls"] for r in json.loads((results / "init-truth.json").read_text())}
    inventory = json.loads(options.inventory.read_text())
    stats = Counter()
    checked = set()
    with tempfile.TemporaryDirectory() as temp, options.output.open("w", newline="") as out:
        twin = Path(temp) / "input.elf"
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(("image", "mode", "site", "field", "expected", "baseline", "updated", "direct_caller_pcs"))
        for image in inventory:
            key = (image["app"], image.get("variant"))
            if key not in truth:
                continue
            checked.add(key)
            for mode, strip in (("symbols", "--strip-debug"), ("stripped", "--strip-all")):
                ref = baseline[image["id"], mode]
                subprocess.run(["arm-none-eabi-strip", strip, "-o", twin, image["path"]], check=True)
                if sha256(twin.read_bytes()).hexdigest() != ref["input"]["sha256"]:
                    raise ValueError(f"Mismatch with recorded input for {image['id']} {mode}")
                functions = {s["address"]: s["name"] for s in ref["signature_matches"]}
                inferred = analyze_workload(twin, functions, ref["rtos"]["family"])
                previous = {r["site"]: r for r in ref["workload"]["tasks"]}
                current = {r["site"]: r for r in inferred["tasks"]}
                observed = {r["site"]: r for r in truth[key] if r["kind"] == "task" and r["from_application"]}
                for site, actual in observed.items():
                    old, new = previous.get(site, {}), current.get(site, {})
                    for field in ("name", "priority"):
                        pcs = new.get("direct_caller_evidence", {}).get(field, ())
                        writer.writerow((image["id"], mode, hex(site), field, actual[field],
                                         old.get(field), new.get(field), " ".join(map(hex, pcs))))
                        for label, value in (("baseline", old.get(field)), ("updated", new.get(field))):
                            status = "missing" if value is None else "correct" if value == actual[field] else "wrong"
                            stats[mode, field, label, status] += 1
    if checked != set(truth):
        raise ValueError(f"Missing builds from inventory: {sorted(set(truth) - checked)}")
    print(f"Checked {len(checked)} images")
    for key, count in sorted(stats.items()):
        print(*key, count)


if __name__ == "__main__":
    main()
