"""Check every layout-matched function against an independent named twin."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib.resources import files
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from elftools.elf.elffile import ELFFile
from firminspector.image import Image
from firminspector.signatures import recover

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import load_digest


def score(item):
    group, name, original = item
    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "unknown.elf"
        subprocess.run(["arm-none-eabi-strip", "--strip-all", "-o", candidate, original], check=True)
        if load_digest(candidate) != load_digest(original):
            raise ValueError(f"stripping changed allocated bytes or addresses in {name}")
        with candidate.open("rb") as stream:
            elf = ELFFile(stream)
            assert elf.get_section_by_name(".symtab") is None and elf.get_section_by_name(".debug_info") is None
            image = Image(elf)
            packs = sorted(files("firminspector").joinpath("data").glob("*.json"))
            matches = recover(image, packs, bundled=packs)
    results = []
    # The names below are used only after the stripped predictions are final.
    symbols = {}
    with original.open("rb") as stream:
        symtab = ELFFile(stream).get_section_by_name(".symtab")
        if symtab:
            for sym in symtab.iter_symbols():
                if sym["st_info"]["type"] == "STT_FUNC" and isinstance(sym["st_shndx"], int):
                    symbols.setdefault(sym["st_value"] & ~1, set()).add(sym.name)
    for match in matches:
        if "sdk_layout_signature" in match["match_methods"]:
            addr, ident = match["address"], match["name"]
            truth = symbols.get(addr, set())
            results.append(dict(address=addr, inferred=ident, original_symbols=sorted(truth),
                                outcome="correct" if ident in truth else "wrong" if truth else "unverifiable",
                                layout_only="sdk_code_signature" not in match["match_methods"]))
    return dict(group=group, image=name, sha256=sha256(original.read_bytes()).hexdigest(), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True, help="four-mode campaign inventory.json")
    parser.add_argument("--versions", type=Path, nargs="*", default=(), help="directories with version manifests")
    parser.add_argument("--threadx", type=Path, help="ThreadX holdout build directory")
    parser.add_argument("--field", type=Path, help="field-study work directory for the Meshtastic named twin")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=6)
    a = parser.parse_args()
    jobs = [(r["group"], r["id"], Path(r["path"])) for r in json.loads(a.inventory.read_text())]
    for directory in a.versions:
        for r in json.loads((directory / "manifest.json").read_text()):
            if r["returncode"] == 0:
                jobs.append(("version-transfer", str(r["elf"]), directory / r["elf"]))
    if a.threadx:
        for r in json.loads((a.threadx / "builds.json").read_text()):
            if r["returncode"] == 0:
                jobs.append(("threadx-holdout", r["app"], a.threadx / r["image"]))
    if a.field:
        jobs.append(("field", "Meshtastic RAK4631", a.field / "case-06/release.elf"))
    with ProcessPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(score, jobs))
    counts = Counter()
    for row in rows:
        for result in row["results"]:
            counts[result["outcome"]] += 1
            if result["layout_only"]:
                counts["additional_" + result["outcome"]] += 1
    report = dict(images=len({row["sha256"] for row in rows}), counts=dict(counts), rows=rows)
    a.output.write_text(json.dumps(report, indent=2) + "\n")
    print(report["images"], dict(counts))


if __name__ == "__main__":
    main()
