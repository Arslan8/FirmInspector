"""Run the CLI with anonymous paths, then join independent labels in the scorer."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from elftools.elf.elffile import ELFFile

MODES = ("original", "symbols", "stripped", "neutral")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(work, fastdyn, treb):
    images = []

    def add(id, family, app, group, path, reference, **extra):
        images.append(
            dict(
                id=id,
                family=family,
                app=app,
                group=group,
                path=str(path),
                reference=reference,
                sha256=digest(path),
                **extra,
            )
        )

    for filename, group in [
        ("zephyr-builds.json", "zephyr-upstream"),
        ("upstream-builds.json", "upstream-demo"),
        ("freertos-builds.json", "freertos-upstream"),
    ]:
        for row in read(work / filename):
            if "elf" not in row:
                continue
            name = row["app"]
            suffix = row.get("board") or row.get("opt") or "default"
            if suffix.startswith("O2-cfg"):
                cohort = "configuration-controls"
            else:
                cohort = group
            image = work / row["elf"]
            add(
                row["family"] + "/" + name + "/" + suffix,
                row["family"],
                name,
                cohort,
                image,
                row["elf"],
                variant=suffix,
                macros=row.get("macros", {}),
            )
    if treb:
        for name in ("compute", "libbench", "algobench", "fwbench", "kernbench"):
            add(
                "treb-" + name,
                "FreeRTOS",
                "treb-" + name,
                "trebuchet",
                treb / name / "fw/O0/RTOSDemo.out",
                "tools/trebuchet/firmware",
                variant="O0",
            )
    for f in read(work / "products/manifest.json"):
        if not f["name"].endswith(".elf"):
            continue
        path = work / "products" / f["name"]
        assert digest(path) == f["sha256"]
        add(f["name"], f["family"], f["project"], "vendor-release", path, f["url"])
    if not fastdyn:
        return images
    for f, key in [
        ("chibios", "ChibiOS"),
        ("nuttx", "NuttX"),
        ("rtthread", "RT-Thread"),
        ("threadx", "ThreadX"),
        ("zephyr", "Zephyr"),
    ]:
        add(
            "fastdyn-" + f,
            key,
            f + "-demo",
            "packaged-demo",
            fastdyn / f"tests/binaries/rtos/{f}.elf",
            "docs/IntrospectionExamples.md",
        )
    add(
        "fastdyn-f429",
        "FreeRTOS",
        "f429-blinky",
        "packaged-demo",
        fastdyn
        / "tests/binaries/freertos_stm32f429i_discovery/freertos_stm32f429i_discovery.elf",
        "tests/integration/README.md",
    )
    add(
        "fastdyn-rtosdemo",
        "FreeRTOS",
        "RTOSDemo",
        "packaged-demo",
        fastdyn / "tests/sample_binaries/RTOS/RTOSDemo.axf",
        "tests/integration/README.md",
    )
    for path in sorted(
        (fastdyn / "virtuals/physics/flight_controllers/courbet/bin").iterdir()
    ):
        if path.name.startswith("ardu"):
            app = path.name.split("_")[0]
            add(
                path.name,
                "ChibiOS",
                app,
                "flight",
                path,
                "ArduPilot 4.x STM32/ChibiOS build profile",
            )
        elif path.name.startswith("px4_fmu-"):
            add(
                path.name,
                "NuttX",
                "px4-v6c",
                "flight",
                path,
                "PX4 FMUv6C NuttX build profile",
            )
    for path in sorted((fastdyn / "tests/idle_firmwares/prebuilt").iterdir()):
        add(
            path.stem,
            None,
            "interrupt-server",
            "bare-metal",
            path,
            "tests/idle_firmwares/README.md",
        )
    # Eliminate byte-identical binaries across all cohorts before counting.
    unique = {}
    for r in images:
        if r["sha256"] in unique:
            prev = unique[r["sha256"]]
            assert prev["family"] == r["family"]
            prev.setdefault("also_present_as", []).append(r["id"])
        else:
            unique[r["sha256"]] = r
    return list(unique.values())


def load_digest(path):
    with path.open("rb") as f:
        elf = ELFFile(f)
        return sorted(
            (
                s["sh_addr"],
                s["sh_size"],
                s["sh_flags"],
                hashlib.sha256(s.data()).hexdigest(),
            )
            for s in elf.iter_sections()
            if s["sh_flags"] & 2 and s["sh_size"] and s["sh_type"] != "SHT_NOBITS"
        )


def neutralize(path):
    """Erase application-specific section names without changing a load address or byte."""
    with path.open("rb") as f:
        e = ELFFile(f)
        hdr = e.header
        sections = list(e.iter_sections())
        table = sections[hdr["e_shstrndx"]]
        base = table["sh_offset"]
        length = table["sh_size"]
        entries = []
        names = bytearray(b"\0")
        offsets = {"": 0}
        keep = {
            ".text",
            ".data",
            ".bss",
            ".rodata",
            ".shstrtab",
            ".ARM.attributes",
            ".ARM.exidx",
            ".ARM.extab",
        }
        order = "<" if e.little_endian else ">"
        for s in sections:
            n = s.name if s.name in keep else ""
            if n not in offsets:
                offsets[n] = len(names)
                names.extend(n.encode() + b"\0")
            entries.append(offsets[n])
        assert len(names) <= length and not (table["sh_flags"] & 2)
        shoff, entsize = hdr["e_shoff"], hdr["e_shentsize"]
    with path.open("r+b") as f:
        f.seek(base)
        f.write(names.ljust(length, b"\0"))
        for i, addr in enumerate(entries):
            f.seek(shoff + i * entsize)
            f.write(struct.pack(order + "I", addr))


def evaluate(image, out, modes):
    original = Path(image["path"])
    result = []
    loads = load_digest(original)
    for mode in modes:
        row = {"id": image["id"], "mode": mode}
        ticket = image["sha256"][:16] + "-" + mode
        raw_path = out / "reports" / (ticket + ".json")
        with tempfile.TemporaryDirectory(prefix="fi-") as tmp:
            anon = Path(tmp) / "input.elf"
            if mode == "original":
                shutil.copyfile(original, anon)
            else:
                subprocess.run(
                    [
                        "arm-none-eabi-strip",
                        "--strip-debug" if mode == "symbols" else "--strip-all",
                        "-o",
                        str(anon),
                        str(original),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                if mode == "neutral":
                    neutralize(anon)
            assert load_digest(anon) == loads, (
                image["id"],
                mode,
                "allocated bytes changed",
            )
            with anon.open("rb") as f:
                elf = ELFFile(f)
                section_names = {s.name for s in elf.iter_sections()}
                row.update(
                    symbol_table=".symtab" in section_names,
                    dwarf=".debug_info" in section_names,
                    named_alloc_sections=sum(
                        bool(s.name) for s in elf.iter_sections() if s["sh_flags"] & 2
                    ),
                )
                if mode in ("stripped", "neutral"):
                    assert not row["symbol_table"] and not row["dwarf"]
            row["input_sha256"] = digest(anon)
            start = time.perf_counter()
            try:
                cmd = [
                    sys.executable,
                    "-m",
                    "firminspector",
                    "inspect",
                    str(anon),
                    "-o",
                    str(raw_path),
                ]
                p = subprocess.run(cmd, text=True, capture_output=True, timeout=360)
                row["elapsed_s"] = round(time.perf_counter() - start, 5)
                if p.returncode:
                    raise RuntimeError((p.stderr or p.stdout)[-1200:])
                report = read(raw_path)
                assert report["input"]["sha256"] == row["input_sha256"]
                row.update(status="completed", family=report["rtos"]["family"])
            except (subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
                row.update(status="error", error=str(e))
        result.append(row)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--fastdyn", type=Path, required=True)
    p.add_argument("--treb", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=10)
    p.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    p.add_argument("--groups", nargs="+")
    p.add_argument(
        "--reference-corpus",
        type=Path,
        help="Select exactly the recorded image IDs when rebuilding on another host",
    )
    args = p.parse_args()
    out = args.out.resolve()
    (out / "reports").mkdir(parents=True, exist_ok=True)
    images = inventory(args.work, args.fastdyn, args.treb)
    if args.reference_corpus:
        expected = {r["id"] for r in read(args.reference_corpus)}
        selected = {r["id"] for r in images}
        if expected - selected:
            raise ValueError(f"Missing reference images: {sorted(expected - selected)}")
        images = [r for r in images if r["id"] in expected]
    if args.groups:
        images = [r for r in images if r["group"] in args.groups]
    (out / "inventory.json").write_text(json.dumps(images, indent=2) + "\n")
    with (
        ThreadPoolExecutor(max_workers=args.jobs) as pool,
        (out / "runs.jsonl").open("w") as results,
    ):
        jobs = {pool.submit(evaluate, img, out, args.modes): img for img in images}
        for job in as_completed(jobs):
            for row in job.result():
                results.write(json.dumps(row, sort_keys=True) + "\n")
            results.flush()
            print(jobs[job]["id"], flush=True)


if __name__ == "__main__":
    main()
