"""Observe pre-scheduler API calls and arguments using stock QEMU and GDB.

Only direct BL calls from application source are eligible for PC-based scoring.
GDB uses the unmodified, symbolized twin. Its data is used by the scorer only.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

APIS = {
    "xTaskCreate": "task",
    "xTaskCreateStatic": "task",
    "xQueueCreateMutex": "mutex",
    "xQueueCreateMutexStatic": "mutex",
    "xQueueCreateCountingSemaphore": "counting",
    "xQueueCreateCountingSemaphoreStatic": "counting",
    "xQueueGenericCreate": "generic",
    "xQueueGenericCreateStatic": "generic_static",
}
READER = """
python
import json, gdb
oracle_out = open({output!r}, "w")
def value(reg):
    return int(gdb.parse_and_eval("$"+reg)) & 0xffffffff
class Api(gdb.Breakpoint):
    def __init__(self,name,pc):
        super().__init__("*"+hex(pc))
        self.api=name
        self.silent=True
    def stop(self):
        regs={{r:value(r) for r in ["r0","r1","r2","sp","lr"]}}
        regs.update(api=self.api, stack_word=int.from_bytes(bytes(gdb.selected_inferior().read_memory(regs["sp"],4)), "little"))
        if self.api.startswith("xTask"):
            regs["name"]=gdb.Value(regs["r1"]).cast(gdb.lookup_type("char").pointer()).string(errors="replace",length=16).split("\\x00",1)[0]
        print(json.dumps(regs), file=oracle_out,flush=True)
        return False
for n,pc in {apis!r}.items(): Api(n,pc)
end
break *{end:#x}
continue
printf "ORACLE_BOUNDARY_PC=%x\\n", $pc
disconnect
quit
"""
call_pattern = re.compile(
    r"^\s*([\da-f]+):\s+[\da-f]+\s+[\da-f]+\s+bl(?:\.w)?\s+[\da-f]+\s+<([^>]+)>", re.M
)


def run_one(item, root, gdb, qemu):
    name, elf, source_names, opt = item
    elf = elf.resolve()
    syms = {}
    for line in subprocess.check_output(
        ["arm-none-eabi-nm", "-n", elf], text=True
    ).splitlines():
        fields = line.split()
        if len(fields) == 3 and (
            fields[2] in APIS or fields[2] == "vTaskStartScheduler"
        ):
            syms[fields[2]] = int(fields[0], 16) & ~1
    end = syms.pop("vTaskStartScheduler")
    with tempfile.TemporaryDirectory(prefix="fi-oracle-") as tmp:
        folder = Path(tmp)
        sock = folder / "gdb"
        out = folder / "rows"
        commands = folder / "run.gdb"
        commands.write_text(
            f"set pagination off\nset confirm off\ntarget remote {sock}\n"
            + READER.format(apis=syms, end=end, output=str(out))
        )
        with (folder / "qemu.log").open("w") as log:
            proc = subprocess.Popen(
                [
                    qemu,
                    "-M",
                    "mps2-an385",
                    "-cpu",
                    "cortex-m3",
                    "-kernel",
                    str(elf),
                    "-display",
                    "none",
                    "-serial",
                    "none",
                    "-monitor",
                    "none",
                    "-S",
                    "-gdb",
                    f"unix:{sock},server=on,wait=off",
                ],
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(200):
                    if sock.exists():
                        break
                    time.sleep(0.01)
                run = subprocess.run(
                    [gdb, "-nx", "-q", "-batch", elf, "-x", commands],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                ok = run.returncode == 0 and f"ORACLE_BOUNDARY_PC={end:x}" in run.stdout
                error = None if ok else (run.stderr + run.stdout)[-650:]
            except subprocess.TimeoutExpired:
                ok = False
                error = "timeout before scheduler boundary"
            finally:
                proc.terminate()
                proc.wait(timeout=5)
        rows = (
            [json.loads(line) for line in out.read_text().splitlines()]
            if out.exists()
            else []
        )
    dis = subprocess.check_output(["arm-none-eabi-objdump", "-d", elf], text=True)
    calls = {int(pc, 16): target for pc, target in call_pattern.findall(dis)}
    for row in rows:
        site = (row["lr"] & ~1) - 4
        direct = calls.get(site) == row["api"]
        source = subprocess.check_output(
            ["arm-none-eabi-addr2line", "-e", elf, "-f", hex(site)], text=True
        ).splitlines()
        row["caller"] = source[0]
        row["source"] = Path(source[1].split(":")[0]).name
        row["site"] = site
        row["direct_verified"] = direct
        row["from_application"] = direct and row["source"] in source_names
        kind = APIS[row["api"]]
        if kind == "mutex":
            kind = {1: "mutex", 4: "recursive_mutex"}.get(row["r0"], "other")
        elif kind in {"generic", "generic_static"}:
            queue_type = row["r2"] if kind == "generic" else row["stack_word"]
            kind = "binary" if queue_type == 3 else "ordinary_queue"
        row["kind"] = kind
        if kind == "task":
            row["priority"] = row["stack_word"]
        for k in ("lr", "sp", "r0", "r1", "r2", "stack_word"):
            del row[k]
    return dict(name=name, opt=opt, complete=ok, error=error, calls=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("--treb", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--gdb", default="gdb-multiarch")
    p.add_argument("--qemu", default="qemu-system-arm")
    p.add_argument("--jobs", type=int, default=5)
    args = p.parse_args()
    pairs = [
        (rec["app"], args.work / rec["elf"], {rec["app"] + ".c"}, rec["opt"])
        for rec in json.loads((args.work / "freertos-builds.json").read_text())
        if "elf" in rec
    ]
    if args.treb:
        pairs += [
            (
                "treb-" + app,
                args.treb / app / "fw/O0/RTOSDemo.out",
                {"main_" + app + ".c"},
                "O0",
            )
            for app in ["compute", "algobench", "libbench", "fwbench", "kernbench"]
        ]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(
            pool.map(lambda row: run_one(row, args.work, args.gdb, args.qemu), pairs)
        )
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
    print(f"{sum(r['complete'] for r in rows)} / {len(rows)} reached the scheduler")


if __name__ == "__main__":
    main()
