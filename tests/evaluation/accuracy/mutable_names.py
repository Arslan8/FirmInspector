"""Check that an ELF's initialized task name cannot override a later firmware write."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from firminspector import inspect_firmware

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from init_oracle import run_one


CASES = {
    "direct": ("", 'pcControllingTaskName = "changed-direct";'),
    "alias": ('static void __attribute__((noinline)) update(const char **p) { *p = "changed-alias"; }',
              "update(&pcControllingTaskName);"),
    "bytes": ('static void __attribute__((noinline)) update(volatile unsigned char *dst) { '
              'const char *p = "changed-bytes"; const unsigned char *src = (const unsigned char *)&p; '
              'for (unsigned i = 0; i < sizeof p; ++i) dst[i] = src[i]; }',
              "update((volatile unsigned char *)&pcControllingTaskName);"),
    "cond": ("static volatile unsigned change = 1;",
             'if (change) pcControllingTaskName = "changed-cond";'),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "freertos", "fastdyn", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--gdb", default="gdb-multiarch")
    parser.add_argument("--qemu", default="qemu-system-arm")
    args = parser.parse_args()
    lib = args.corpus / "freertos-build/O0"
    kernel = args.freertos / "FreeRTOS"
    common = kernel / "Demo/Common"
    original = (common / "Minimal/AbortDelay.c").read_text()
    marker = "    void vCreateAbortDelayTasks( void )\n    {"
    assert original.count(marker) == 1, "unexpected upstream source"
    linker = args.fastdyn / "tools/trebuchet/firmware/compute/gcc/mps2_m3.ld"
    objects = [lib / (name + ".o") for name in (
        "tasks", "list", "queue", "timers", "event_groups", "stream_buffer", "heap_4", "port", "hooks", "startup_gcc")]
    include = [lib, common / "include", kernel / "Source/include", kernel / "Source/portable/GCC/ARM_CM3"]
    results = []
    for case, (decl, store) in CASES.items():
        folder = args.out.resolve() / case
        folder.mkdir(parents=True, exist_ok=True)
        source, elf = folder / "AbortDelay.c", folder / "app.elf"
        source.write_text(original.replace(marker, f"{decl}\n{marker}\n        {store}"))
        subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-m3", "-mthumb", "-ffreestanding", "-g3", "-O0",
                        "-ffunction-sections", "-fdata-sections", *["-I" + str(p) for p in include],
                        source, lib / "AbortDelay/main.c", *objects, "-T", linker, "-Wl,--gc-sections",
                        "-nostartfiles", "--specs=nano.specs", "--specs=nosys.specs", "-lm", "-o", elf], check=True)
        observed = run_one((case, elf, {"AbortDelay.c"}, "O0"), folder, args.gdb, args.qemu)
        assert observed["complete"], observed["error"]
        truth = {x["site"]: x["name"] for x in observed["calls"] if x["from_application"] and x["kind"] == "task"}
        assert sorted(truth.values()) == ["AbtBlk", "changed-" + case]
        report = inspect_firmware(elf)
        tasks = {t["site"]: t.get("name") for t in report["workload"]["tasks"]}
        assert truth.keys() <= tasks.keys()
        for site, name in truth.items():
            prediction = tasks[site]
            assert prediction == name or (name != "AbtBlk" and prediction is None), (case, site, name, prediction)
            results.append(dict(case=case, sha256=report["input"]["sha256"], site=hex(site),
                                observed=name, predicted=prediction))
    (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
