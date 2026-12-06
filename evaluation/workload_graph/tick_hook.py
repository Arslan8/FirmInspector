"""Run the upstream ISR stream-buffer demo with its documented periodic sender enabled."""
import argparse
import json
from pathlib import Path
import subprocess

from firminspector.object_observation import observe_workload


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ("corpus", "freertos", "fastdyn", "out"):
        cli.add_argument(field, type=Path)
    cli.add_argument("--gdb", default="gdb-multiarch")
    cli.add_argument("--qemu", default="qemu-system-arm")
    a = cli.parse_args()
    work = a.corpus / "freertos-build"
    lib = work / "O0"
    rt = a.freertos / "FreeRTOS"
    src = rt / "Demo/Common"
    a.out.mkdir(exist_ok=True, parents=True)
    main_c = lib / "StreamBufferInterrupt/main.c"
    hooks = (work / "hooks.c").read_text()
    marker = "void vApplicationTickHook(void) {}"
    assert hooks.count(marker) == 1
    routed = '#include "StreamBufferInterrupt.h"\nvoid vApplicationTickHook(void) { vBasicStreamBufferSendFromISR(); }'
    hooks_c = a.out / "hooks.c"
    hooks_c.write_text(hooks.replace(marker, routed))
    objects = [lib / (name + ".o") for name in
               ("tasks", "list", "queue", "timers", "event_groups", "stream_buffer", "heap_4", "port", "startup_gcc")]
    includes = (lib, src / "include", rt / "Source/include", rt / "Source/portable/GCC/ARM_CM3")
    elf = a.out / "tick-stream.elf"
    linker = a.fastdyn / "tools/trebuchet/firmware/compute/gcc/mps2_m3.ld"
    subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-m3", "-mthumb", "-ffreestanding", "-g3", "-O0",
                    "-ffunction-sections", "-fdata-sections", *["-I" + str(p) for p in includes],
                    src / "Minimal/StreamBufferInterrupt.c", main_c, hooks_c, *objects, "-T", linker,
                    "-Wl,--gc-sections", "-nostartfiles", "--specs=nano.specs", "--specs=nosys.specs", "-lm",
                    "-o", elf], check=True)
    report = observe_workload(elf, max_events=48, timeout=20, qemu=a.qemu, gdb=a.gdb)
    (a.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    sent = {e["object"] for e in report["edges"] if e["actor"] == {"kind": "exception", "number": 15} and
            e["operation"] == "send" and e["origin"] == "outermost_api"}
    received = {e["object"] for e in report["edges"] if e["actor"].get("name") == "StrIntRx" and
                e["operation"] == "receive" and e["origin"] == "outermost_api"}
    assert report["status"] == "completed_window" and sent & received, (report.get("detail"), sent, received)


if __name__ == "__main__":
    main()
