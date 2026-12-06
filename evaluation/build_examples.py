"""Build a declared set of upstream applications. Record failures alongside successes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess

RIOT = (
    "blinky hello-world default ipc_pingpong thread_duel timer_periodic_wakeup "
    "saul riot_and_cpp posix_select posix_sockets gnrc_minimal gnrc_networking "
    "nanocoap_server gcoap filesystem psa_crypto benchmark_udp"
).split()
CHIBIOS = (
    "RT-STM32F407-DISCOVERY RT-STM32F407-DISCOVERY-G++ NIL-STM32F303-DISCOVERY "
    "CMSIS-STM32F407-DISCOVERY NASA-OSAL-STM32F407-DISCOVERY RT-STM32F103-OLIMEX_STM32_P103-FATFS "
    "RT-STM32G474RE-NUCLEO64-SB_HOST_STATIC RT-STM32G474RE-NUCLEO64-SB_HOST_DYNAMIC "
    "RT-STM32G474RE-DISCOVERY-DPOW1 RT-STM32F469I-EVAL-SDP-CK1Z"
).split()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    work = args.work.resolve()
    rows = []
    for app in RIOT:
        rows.append(("RIOT", app, work / "RIOT/examples" / app))
    for app in CHIBIOS:
        rows.append(("ChibiOS", app, work / "ChibiOS/demos/STM32" / app))
    logs = work / "sample-logs"
    logs.mkdir(exist_ok=True)

    def build(item):
        family, app, source = item
        cmd = ["make", "-C", str(source), "-j4"]
        if family == "RIOT":
            cmd += ["BOARD=nucleo-f401re"]
        with (logs / (app + ".log")).open("w") as out:
            try:
                rc = subprocess.run(
                    cmd, stdout=out, stderr=subprocess.STDOUT, timeout=300
                ).returncode
            except subprocess.TimeoutExpired:
                rc = -1
        pattern = "bin/nucleo-f401re/*.elf" if family == "RIOT" else "build/*.elf"
        files = sorted(source.glob(pattern))
        record = dict(family=family, app=app, returncode=rc)
        if rc == 0 and len(files) == 1:
            record.update(elf=str(files[0].relative_to(work)), sha256=sha(files[0]))
        print(family, app, rc, flush=True)
        return record

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        records = list(pool.map(build, rows))
    (work / "upstream-builds.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
