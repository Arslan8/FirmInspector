#!/usr/bin/env python3
"""Score frozen FirmInspector on independently published product binaries."""
import argparse
import base64
import hashlib
import json
import re
from pathlib import Path
import struct
import subprocess
from urllib.request import Request, urlopen
from zipfile import ZipFile
from io import BytesIO
import zlib

from elftools.elf.elffile import ELFFile
import firminspector
from firminspector import inspect_firmware

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def elf_sections(path):
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        return [(s["sh_addr"], s.data()) for s in elf.iter_sections()
                if s["sh_flags"] & 2 and s["sh_size"] and s["sh_type"] != "SHT_NOBITS"]


def firmware(case, data, directory):
    """Wrap deployed flash bytes at release addresses, with no local symbol metadata."""
    output = directory / "firmware.elf"
    kind = case["format"]
    if kind == "elf":
        original = directory / "release.elf"
        original.write_bytes(data)
        run(["arm-none-eabi-objcopy", "--strip-all", "release.elf", output.name], directory)
        assert elf_sections(original) == elf_sections(output)
        return output

    if kind == "ihex":
        (directory / "input.hex").write_bytes(data)
        run(["arm-none-eabi-objcopy", "-I", "ihex", "-O", "elf32-littlearm",
             "-B", "arm", "input.hex", "input.o"], directory)
        ranges = sorted(elf_sections(directory / "input.o"))
    else:
        base = int(case["base"], 0)
        if kind == "px4":
            envelope = json.loads(data)
            assert envelope["magic"] == "PX4FWv1"
            data = zlib.decompress(base64.b64decode(envelope["image"], validate=True))
            assert len(data) == envelope["image_size"]
        elif kind == "mcuboot":
            assert struct.unpack_from("<I", data)[0] == 0x96F3B83D
            header = struct.unpack_from("<H", data, 8)[0]
            size = struct.unpack_from("<I", data, 12)[0]
            assert 32 <= header and header + size <= len(data)
            base += header
            data = data[header:header + size]
        elif kind != "bin":
            raise ValueError(kind)
        ranges = [(base, data)]

    reset = struct.unpack_from("<I", ranges[0][1], 4)[0]
    assert reset & 1 and any(a <= reset - 1 < a + len(b) for a, b in ranges)
    headers, sections, assembler = [], [], []
    for i, (addr, payload) in enumerate(ranges):
        name = f"p{i}"
        (directory / f"{name}.bin").write_bytes(payload)
        assembler += [f'.section .{name}, "ax", %progbits', f'.incbin "{name}.bin"']
        headers.append(f"{name} PT_LOAD FLAGS(5);")
        sections.append(f".{name} 0x{addr:x} : {{ *(.{name}) }} :{name}")
    (directory / "payload.s").write_text("\n".join(assembler) + "\n")
    (directory / "layout.ld").write_text("PHDRS {\n" + "\n".join(headers) +
                                            "\n} SECTIONS {\n" + "\n".join(sections) +
                                            "\n/DISCARD/ : { *(.ARM.attributes) } }\n")
    run(["arm-none-eabi-as", "-o", "payload.o", "payload.s"], directory)
    run(["arm-none-eabi-ld", "--strip-all", "-n", "-e", hex(reset),
         "-T", "layout.ld", "-o", output.name, "payload.o"], directory)
    if sorted(elf_sections(output)) != ranges:
        raise ValueError("Repackaging changed flash addresses or bytes")
    return output


def evidence(path, *, validate_tasks=False):
    report = inspect_firmware(path, use_dwarf=False)
    rtos = report["rtos"]
    row = dict(input_sha256=report["input"]["sha256"], predicted=rtos["family"],
                status=rtos["status"], evidence=rtos["evidence"],
                qualified=rtos["qualified_families"],
                workload_coverage=report["workload"]["coverage"],
                tasks=len(report["workload"]["tasks"]),
                semaphores=len(report["workload"]["semaphores"]),
                config_fields={k: v["value"] for k, v in report["configuration"].items()
                               if isinstance(v, dict) and v.get("value") is not None})
    if validate_tasks:
        # Independent GNU decoder and linker symbol labels, without guesswork on indirect targets.
        disasm = subprocess.check_output(["arm-none-eabi-objdump", "-d", str(path)], text=True)
        task_sites = set()
        for line in disasm.splitlines():
            match = re.match(r"^\s*([\da-f]+):.*\s(?:blx?|b(?:\.[wn])?)\s+[\da-f]+ <xTaskCreate(?:Static)?>$", line)
            if match:
                task_sites.add(int(match.group(1), 16))
        predicted = {task["site"] for task in report["workload"]["tasks"]}
        row["objdump_task_sites"] = sorted(task_sites)
        row["task_sites_match_objdump"] = predicted == task_sites
        row["requested_priority_histogram"] = report["workload"]["known_initial_priority_site_counts"]
        if predicted != task_sites:
            raise ValueError(f"Task sites disagree with GNU objdump: {predicted ^ task_sites}")
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--output", type=Path, default=HERE / "results.json")
    args = p.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    package = Path(firminspector.__file__).parent
    code = hashlib.sha256()
    for path in sorted(package.rglob("*")):
        if path.suffix in {".py", ".json", ".def"}:
            code.update(str(path.relative_to(package)).encode() + b"\0" + path.read_bytes() + b"\0")
    result = {"source_and_signatures_sha256":code.hexdigest(), "binutils":subprocess.check_output(
        ["arm-none-eabi-objcopy", "--version"], text=True).splitlines()[0], "cases":[]}
    for i, case in enumerate(json.loads((HERE / "manifest.json").read_text()), 1):
        directory = args.work / f"case-{i:02}"
        directory.mkdir(exist_ok=True)
        artifact = args.work / case["asset"]
        if not artifact.exists():
            req = Request(case["url"], headers={"User-Agent":"FirmInspector-release-evaluation"})
            with urlopen(req, timeout=120) as response:
                data = response.read()
            if digest(data) != case["asset_sha256"]:
                raise ValueError("Downloaded asset failed its pinned checksum")
            artifact.write_bytes(data)
        data = artifact.read_bytes()
        if digest(data) != case["asset_sha256"]:
            raise ValueError("Cached asset failed its pinned checksum")
        if case["member"]:
            data = ZipFile(BytesIO(data)).read(case["member"])
        path = firmware(case, data, directory)
        row = {"project":case["project"], "expected":case["expected_family"],
               "asset_member_sha256":digest(data),
               "flash_file_bytes":sum(len(b) for _, b in elf_sections(path)),
               "blind":evidence(path)}
        if case["format"] == "elf":
            row["as_shipped_symbols_no_dwarf"] = evidence(directory / "release.elf", validate_tasks=True)
        result["cases"].append(row)
        print(f'{row["project"]}: {row["blind"]["status"]} {row["blind"]["predicted"]}', flush=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
