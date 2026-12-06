"""Check statically declared ArduCopter scheduler registrations against source.

The scorer consumes an independently generated inspection profile. Source is
used only here to establish validation labels for the six scheduler calls.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def demangle(symbol):
    return subprocess.check_output(["arm-none-eabi-c++filt", symbol or ""], text=True).strip()


def score(repo, elf, workload):
    hal = repo / "libraries/AP_HAL_ChibiOS"
    cpp = (hal / "Scheduler.cpp").read_text()
    header = (hal / "Scheduler.h").read_text()
    body = cpp.split("void Scheduler::init()", 1)[1].split("\n}", 1)[0]
    body = re.sub(r"/\*.*?\*/|//[^\n]*", "", body, flags=re.S)
    defines = dict(re.findall(r"^#define\s+(APM_\w+_PRIORITY)\s+(\d+)\s*$", header, flags=re.M))
    pattern = r"chThdCreateStatic\(\s*\w+\s*,\s*sizeof\(\w+\)\s*,\s*(APM_\w+_PRIORITY)\s*,\s*(_\w+_thread)\s*,"
    decls = re.findall(pattern, body)
    if len(decls) != body.count("chThdCreateStatic(") or not decls:
        raise ValueError("one or more scheduler declarations do not match the independent source oracle")
    expected = sorted((entry, int(defines[prio])) for prio, entry in decls)
    result = []
    for row in workload["tasks"]:
        if demangle(row["caller"]) == "ChibiOS::Scheduler::init()":
            name = demangle(row["entry_name"]).split("(")[0].split("::")[-1]
            result.append((name, row["priority"]))
    observed = sorted(result)
    correct = len(set(expected) & set(observed))
    rev = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
    return dict(source_revision=rev, sha256=hashlib.file_digest(elf.open("rb"), "sha256").hexdigest(),
                declaration_scope="Direct chThdCreateStatic calls in AP_HAL_ChibiOS::Scheduler::init for Courbet build",
                configuration="GCC -O0 Cortex-M4, source checkout validated against linked startup sites; no live thread census",
                expected=expected, reported=observed, correct_entry_priority_pairs=correct,
                expected_count=len(expected), reported_count=len(observed), exact=(expected == observed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="Matching ArduPilot source checkout")
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from firminspector.workload import analyze_workload
    result = score(args.repo, args.elf, analyze_workload(args.elf, {}, "ChibiOS"))
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
