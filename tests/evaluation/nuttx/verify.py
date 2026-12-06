"""Compare FirmInspector's NuttX registration sites with independent GNU binutils."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from firminspector import inspect_firmware

TASKS = {"task_create", "kthread_create", "pthread_create"}
SYNC = {"nxsem_init", "sem_init", "nxmutex_init", "pthread_mutex_init"}
LABEL = re.compile(r"^([0-9a-fA-F]+) <(.+)>:$")
BRANCH = re.compile(
    r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{4,8}\s+)+(bl|b(?:\.[nw])?)\s+([0-9a-f]+)\s+<"
)
HERE = Path(__file__).resolve().parent


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def symbols(path):
    funcs = {}
    for line in run("arm-none-eabi-nm", "-n", "--defined-only", path).splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in ("t", "T", "w", "W"):
            funcs[parts[2]] = int(parts[0], 16)
    return funcs


def branch_oracle(path, funcs):
    entries = {pc for name, pc in funcs.items() if name in TASKS | SYNC}
    task_entries = {pc for name, pc in funcs.items() if name in TASKS}
    direct = {"tasks": set(), "semaphores": set()}
    caller = None
    with subprocess.Popen(
        ["arm-none-eabi-objdump", "-d", path], text=True, stdout=subprocess.PIPE
    ) as proc:
        for line in proc.stdout:
            m = LABEL.match(line.rstrip())
            if m:
                caller = int(m.group(1), 16)
                continue
            b = BRANCH.match(line)
            if b and caller not in entries:
                site, target = int(b.group(1), 16), int(b.group(3), 16)
                if target in entries:
                    direct["tasks" if target in task_entries else "semaphores"].add(
                        (site, target)
                    )
        if proc.wait():
            raise RuntimeError("objdump failed")
    return direct


def score(path, expect):
    r = inspect_firmware(path, use_dwarf=False)
    w = r["workload"]
    out = dict(family=r["rtos"]["family"], coverage=w["coverage"])
    for kind, truth in expect.items():
        predicted = {(t["site"], t["target"]) for t in w[kind]}
        out[kind] = dict(
            oracle=len(truth),
            reported=len(predicted),
            exact=len(predicted & truth),
            missed=sorted(truth - predicted),
            extra=sorted(predicted - truth),
        )
    out["tasks"]["known_entry"] = sum(t["entry"] is not None for t in w["tasks"])
    out["tasks"]["known_priority"] = sum(t["priority"] is not None for t in w["tasks"])
    out["tasks"]["sites"] = w["tasks"]
    out["semaphores"]["kinds"] = dict(Counter((t["kind"] for t in w["semaphores"])))
    return out


def typed_queue_workers(path, named, gdb):
    # Two calls have immediate priorities and PC-relative literal loads for the
    # entry. Independently decode the GNU instruction/word listing. GDB reads
    # the linked name string and NuttX function prototype from the original.
    out = []
    for name in ("work_start_highpri", "work_start_lowpri"):
        asm = run("arm-none-eabi-objdump", "-d", "--disassemble=" + name, path)
        before, after = re.split(r"\bbl\s+[0-9a-f]+ <kthread_create>", asm, maxsplit=1)
        callpc = int(re.findall(r"^\s*([0-9a-f]+):", before, re.M)[-1], 16)
        priority = int(re.findall(r"movs\s+r1, #(\d+)", before)[-1])
        words = {
            int(k, 16): int(v, 16)
            for k, v in re.findall(
                r"^\s*([0-9a-f]+):\s+[0-9a-f]+\s+\.word\s+0x([0-9a-f]+)", after, re.M
            )
        }
        args = {
            int(reg): words[int(addr, 16)]
            for reg, addr in re.findall(
                r"ldr\s+r([03]), \[pc, #[0-9]+\]\s+@ \(([0-9a-f]+)", before
            )
        }
        info = run(
            gdb,
            "-nx",
            "-batch",
            "-iex",
            "set auto-load off",
            path,
            "-ex",
            "ptype kthread_create",
            "-ex",
            "x/s " + hex(args[0]),
            "-ex",
            "info symbol " + hex(args[3] & ~1),
        )
        task_name = re.search(r':\s*"(.*?)"', info).group(1)
        report = next(t for t in named["tasks"]["sites"] if t["site"] == callpc)
        out.append(
            dict(
                site=callpc,
                caller=name,
                name=task_name,
                priority=priority,
                entry=args[3] & ~1,
                gdb=info.strip(),
                exact=(task_name, priority, args[3] & ~1)
                == (report["name"], report["priority"], report["entry"]),
            )
        )
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fastdyn", type=Path, required=True)
    p.add_argument("--gdb", default="gdb-multiarch")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    cases = []
    manifest = json.loads((HERE.parent / "results" / "corpus.json").read_text())
    root = a.fastdyn / "virtuals/physics/flight_controllers/courbet/bin"
    for c in manifest:
        if c["family"] != "NuttX":
            continue
        path = (
            root / c["id"]
            if c["group"] == "flight"
            else a.fastdyn / "tests/binaries/rtos/nuttx.elf"
        )
        assert sha256(path.read_bytes()).hexdigest() == c["sha256"]
        expect = branch_oracle(path, symbols(path))
        named = score(path, expect)
        with tempfile.TemporaryDirectory() as tmp:
            stripped = Path(tmp) / "anonymous.elf"
            subprocess.run(
                ["arm-none-eabi-strip", "--strip-all", "-o", stripped, path], check=True
            )
            blind = score(stripped, expect)
        row = dict(id=c["id"], sha256=c["sha256"], named=named, stripped=blind)
        if "v1.13.3" in path.name:
            row["typed_queue_workers"] = typed_queue_workers(path, named, a.gdb)
        cases.append(row)
        print(
            path.name,
            [
                (k, named[k]["oracle"], named[k]["exact"], len(named[k]["extra"]))
                for k in ("tasks", "semaphores")
            ],
            flush=True,
        )
    a.output.write_text(
        json.dumps(
            dict(
                binutils=run("arm-none-eabi-objdump", "--version").splitlines()[0],
                cases=cases,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
