"""Preserve full machine-readable inference output without input firmware."""

import argparse
import gzip
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("campaign", type=Path)
    p.add_argument("artifact", type=Path)
    a = p.parse_args()
    inputs = {
        r["id"]: r for r in json.loads((a.campaign / "inventory.json").read_bytes())
    }
    runs = sorted(
        (json.loads(l) for l in (a.campaign / "runs.jsonl").read_text().splitlines()),
        key=lambda r: (r["id"], r["mode"]),
    )
    with (
        a.artifact.open("wb") as dest,
        gzip.GzipFile(fileobj=dest, mode="wb", filename="", mtime=0) as fg,
    ):
        for run in runs:
            stem = inputs[run["id"]]["sha256"][:16] + "-" + run["mode"]
            rpath = a.campaign / "reports" / (stem + ".json")
            report = (
                json.loads(rpath.read_bytes()) if run["status"] == "completed" else None
            )
            fg.write(
                (
                    json.dumps(
                        {"id": run["id"], "mode": run["mode"], "report": report},
                        separators=(",", ":"),
                        sort_keys=True,
                    )
                    + "\n"
                ).encode()
            )


if __name__ == "__main__":
    main()
