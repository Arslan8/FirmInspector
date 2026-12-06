"""Audit FreeRTOS object-site coverage on original and stripped copies of identical machine code.

The reference uses GNU Arm tools and the named original. It enumerates direct
transfers to public object API families independently of the inspector's catalog.
Every count is per linked transfer PC, irrespective of execution or task identity.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from firminspector import inspect_firmware


# These calls concern the daemon, callback dispatch or reset of the whole timer
# subsystem. They do not take, create, or operate on a particular timer handle.
_NON_OBJECT = {"xTimerCreateTimerTask", "xTimerGetTimerDaemonTaskHandle", "xTimerPendFunctionCall",
               "xTimerPendFunctionCallFromISR", "vTimerResetState"}
# Match branch mnemonics separately to avoid treating bkpt, bic, etc. as branches.
_TRANSFER = re.compile(r"^\s*([\da-f]+):\s+(?:blx?|b(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le|al)?)"
                       r"(?:\.[nw])?\s+([\da-f]+)\s+<", re.MULTILINE)
_FAMILY = re.compile(r"^(?:v|x|ux|uc|ul|pc|pv|px)(Queue|StreamBuffer|EventGroup|Timer)(?=[A-Z])")
_FAMILIES = {"Queue": "queue", "StreamBuffer": "stream_buffer", "EventGroup": "event_group", "Timer": "timer"}


def _family(api):
    if api in _NON_OBJECT:
        return None
    match = _FAMILY.match(api)
    if match:
        return _FAMILIES[match[1]]
    if re.match(r"^(?:v|x|ul)Task(?:Generic)?Notify[A-Za-z]*$", api):
        return "task_notification"
    return None


def run(*args):
    return subprocess.check_output(args, text=True)


def reference(elf):
    labels = defaultdict(set)
    for line in run("arm-none-eabi-nm", "-n", "--defined-only", elf).splitlines():
        cols = line.split()
        if len(cols) == 3 and cols[1] in ("t", "T", "W", "w"):
            labels[int(cols[0], 16)].add(cols[2])
    text = run("arm-none-eabi-objdump", "-dw", "--no-show-raw-insn", elf)
    expected = {}
    ambiguous = []
    for site_hex, target_hex in _TRANSFER.findall(text):
        pc, target = int(site_hex, 16), int(target_hex, 16)
        apis = [name for name in labels.get(target, ()) if _family(name)]
        if len(apis) > 1:
            ambiguous.append({"site": pc, "target": target, "aliases": sorted(apis)})
        elif apis:
            api = apis[0]
            expected[pc] = (target, api, _family(api), "objects" if "Create" in api else "operations")
    return expected, ambiguous


def provenance(elf, sites):
    if not sites:
        return {}
    output = run("arm-none-eabi-addr2line", "-a", "-f", "-i", "-e", elf, *(hex(pc) for pc in sorted(sites)))
    scopes = {}
    for entry in re.split(r"^0x([0-9a-f]+)\n", output, flags=re.MULTILINE)[1:]:
        if "\n" not in entry:
            pc = int(entry, 16)
        else:
            location = entry.splitlines()[-1].split(":")[0]  # outer physical caller
            if "/Demo/Common/Minimal/" in location.replace("\\", "/"):
                scopes[pc] = "application"
            elif location == "??":
                scopes[pc] = "unknown"
            else:
                scopes[pc] = "kernel_or_harness"
    return scopes


def _records(report):
    graph = report["workload"]["object_graph"]
    rows = {}
    for role in ("objects", "operations"):
        for row in graph[role]:
            pc = row["site"]
            if pc in rows:
                raise ValueError(f"duplicate predicted transfer at {pc:#x}")
            rows[pc] = (row["target"], row["api"], row["family"], role)
    return rows


def score_image(job):
    root, rec = job
    elf = root / rec["elf"]
    assert hashlib.sha256(elf.read_bytes()).hexdigest() == rec["sha256"]
    truth, ambiguous = reference(elf)
    modes = {}
    with tempfile.TemporaryDirectory() as tmp:
        stripped = Path(tmp) / "unknown.elf"
        subprocess.run(["arm-none-eabi-strip", "--strip-all", "-o", stripped, elf], check=True)
        for mode, image in (("dwarf", elf), ("stripped", stripped)):
            doc = inspect_firmware(image)
            if mode == "dwarf" and not doc["debug"]["present"]:
                raise ValueError(f"missing original debug data: {elf}")
            modes[mode] = (doc["input"]["sha256"], _records(doc))
    sites = set(truth).union(*(predictions for _, predictions in modes.values()))
    scopes = provenance(elf, sites.difference(row["site"] for row in ambiguous))
    rows = []
    for pc in sorted(scopes):
        ref = truth.get(pc)
        row = {"pc": pc, "scope": scopes[pc], "truth": ref}
        for mode, (_, predictions) in modes.items():
            row[mode] = predictions.get(pc)
        rows.append(row)
    return {"app": rec["app"], "variant": rec["opt"], "sha256": rec["sha256"],
            "stripped_sha256": modes["stripped"][0], "ambiguous_reference": ambiguous, "sites": rows}


def summarize(images):
    counts = defaultdict(Counter)
    for image in images:
        for row in image["sites"]:
            truth = row["truth"]
            for mode in ("dwarf", "stripped"):
                predicted = row[mode]
                if truth:
                    stats = counts[(mode, row["scope"], truth[2], truth[3])]
                    stats["reference"] += 1
                    if truth == predicted:
                        stats["correct"] += 1
                    else:
                        stats["missed"] += 1
                if predicted and truth != predicted:
                    counts[(mode, row["scope"], predicted[2], predicted[3])]["extra"] += 1
    return [{"mode": k[0], "caller_scope": k[1], "family": k[2], "kind": k[3], **counts[k]}
            for k in sorted(counts)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()
    manifest = json.loads((args.corpus / "freertos-builds.json").read_text())
    if any(row["returncode"] for row in manifest):
        raise ValueError("The input manifest contains failed builds")
    with ProcessPoolExecutor(args.jobs) as pool:
        images = list(pool.map(score_image, ((args.corpus, row) for row in manifest)))
    summary = summarize(images)
    data = dict(method="GNU direct transfer PC, numeric destination, public API name, family, role",
                toolchain=run("arm-none-eabi-objdump", "--version").splitlines()[0],
                images=images, summary=summary)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as f:
        with gzip.GzipFile(fileobj=f, mode="wb", filename="", mtime=0) as out:
            out.write((json.dumps(data, separators=(",", ":")) + "\n").encode())
    print(json.dumps([row for row in summary if row["caller_scope"] == "application"], indent=2))


if __name__ == "__main__":
    main()
