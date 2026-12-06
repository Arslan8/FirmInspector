"""Blind-to-inference reference checks for reported identities and site precision."""

from collections import Counter, defaultdict
import argparse
import csv
import json
import re
import subprocess
from pathlib import Path
from campaign import read


def symbols(image):
    mapping = defaultdict(set)
    for line in subprocess.check_output(
        ["arm-none-eabi-nm", "--defined-only", image],
        text=True,
        stderr=subprocess.DEVNULL,
    ).splitlines():
        c = line.split()
        if len(c) == 3 and c[1] in ("t", "T", "w", "W"):
            mapping[int(c[0], 16) & ~1].add(c[2])
    return mapping


def freertos_calls(image):
    calls = {}
    dis = subprocess.check_output(["arm-none-eabi-objdump", "-d", image], text=True)
    pattern = r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{4}\s+){1,2}(bl|b(?:\.w|\.n)?|blx)\s+([0-9a-f]+)\s+<([^>]+)>"
    for m in re.finditer(pattern, dis, re.M):
        calls[int(m[1], 16)] = (int(m[3], 16), m[4])
    return calls


def static_table_members(linkmap):
    """Resolve named *input* section start addresses from the final link map."""
    text = linkmap.read_text()
    # Skip the 'Discarded input sections' preamble. Only image contributions count.
    text = text.split("Linker script and memory map", 1)[1]
    pattern = r"^ \.(?P<t>_k_sem|__static_thread_data)\.static\.[^\s]+\s+(?P<addr>0x[0-9a-f]+)\s+0x[0-9a-f]+\s+\S"
    output = {"task": set(), "semaphore": set()}
    for m in re.finditer(pattern, text, re.M):
        output["task" if m["t"] == "__static_thread_data" else "semaphore"].add(
            int(m["addr"], 16)
        )
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("campaign", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    rows = read(a.campaign / "inventory.json")
    counters = defaultdict(Counter)
    record = []
    for r in rows:
        path = Path(r["path"])
        name_at = symbols(path)
        guests = ("trebuchet", "freertos-upstream", "configuration-controls")
        calls = freertos_calls(path) if r["group"] in guests else None
        zeph = (
            static_table_members(path.with_name("zephyr.map"))
            if r["group"] == "zephyr-upstream"
            else None
        )
        for mode in ("original", "symbols", "stripped", "neutral"):
            report = read(
                a.campaign / "reports" / (r["sha256"][:16] + "-" + mode + ".json")
            )
            wk = report["workload"]
            sig = report["signature_matches"]

            def save(metric, outcome, site=None, actual=None, pred=None):
                counters[metric + "/" + mode][outcome] += 1
                if site is not None:
                    record.append(
                        dict(
                            id=r["id"],
                            mode=mode,
                            metric=metric,
                            site=hex(site),
                            outcome=outcome,
                            original=actual,
                            prediction=pred,
                        )
                    )

            save("image_has_signature_match", "yes" if sig else "no")
            for s in sig:
                address = s["address"]
                name = s["name"]
                aliases = name_at.get(address, set())
                outcome = (
                    "exact"
                    if name in aliases
                    else "different"
                    if aliases
                    else "unverifiable"
                )
                save(
                    "signature_match", outcome, address, "|".join(sorted(aliases)), name
                )
            for typ in ("task", "semaphore"):
                reported = wk[typ + "s"]
                if calls is not None:
                    for x in reported:
                        if x.get("origin") == "static_descriptor":
                            continue
                        target, actual = calls.get(x["site"], (None, None))
                        exact = target == x["target"] and actual == x["api"]
                        same_abi = (target == x["target"] and actual == "xTaskCreate"
                                    and x["api"] == "freertos_dynamic_task_constructor")
                        save(
                            "reported_" + typ + "_target",
                            "exact"
                            if exact
                            else "verified_dynamic_creator_abi"
                            if same_abi
                            else "different"
                            if actual
                            else "unverifiable",
                            x["site"],
                            actual,
                            x["api"],
                        )
                if zeph is not None:
                    # All objects in these declarations have one input section
                    # apiece. Compare sets to count TP, FP and FN.
                    predicted = {
                        x["site"]
                        for x in reported
                        if x.get("origin") == "static_descriptor"
                    }
                    for site in zeph[typ] | predicted:
                        save(
                            "linked_static_" + typ,
                            "tp"
                            if site in zeph[typ] & predicted
                            else "fp"
                            if site in predicted
                            else "fn",
                            site,
                            site in zeph[typ],
                            site in predicted,
                        )
    with (a.out / "validation.csv").open("w") as f:
        wr = csv.DictWriter(f, record[0].keys())
        wr.writeheader()
        wr.writerows(record)
    (a.out / "validation.json").write_text(
        json.dumps(dict(counters), sort_keys=True, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
