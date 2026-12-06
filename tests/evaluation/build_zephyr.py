"""Build a fixed sample suite from Zephyr v3.7.0 on two Cortex-M boards."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess

APPS = (
    "hello_world synchronization philosophers kernel/condition_variables/condvar kernel/condition_variables/simple kernel/metairq_dispatch "
    "basic/minimal basic/hash_map basic/sys_heap cpp/hello_world cpp/cpp_synchronization "
    "posix/env posix/eventfd posix/gettimeofday posix/philosophers posix/uname "
    "subsys/console/echo subsys/console/getchar subsys/console/getline subsys/logging/logger "
    "subsys/logging/dictionary subsys/shell/shell_module subsys/smf/hsm_psicc2 subsys/task_wdt "
    "subsys/zbus/hello_world subsys/zbus/msg_subscriber subsys/zbus/confirmed_channel "
    "subsys/zbus/work_queue subsys/zbus/priority_boost userspace/hello_world_user userspace/prod_consumer"
).split()
BOARDS = ("mps2/an385", "qemu_cortex_m3")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    work = args.work.resolve()
    source = work / "zephyr"
    base = work / "zephyr-build"
    base.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        ZEPHYR_BASE=str(source),
        ZEPHYR_TOOLCHAIN_VARIANT="cross-compile",
        CROSS_COMPILE="/usr/bin/arm-none-eabi-",
    )

    def build(pair):
        app, board = pair
        slug = app.replace("/", "-") + "_" + board.replace("/", "-")
        out = base / slug
        modules = [str(work / "modules/hal" / d) for d in ("cmsis", "ti")]
        command = [
            "cmake",
            "-GNinja",
            "-S",
            str(source / "samples" / app),
            "-B",
            str(out),
            "-DBOARD=" + board,
            "-DSYSROOT_DIR=/usr/lib/arm-none-eabi",
            "-DZEPHYR_MODULES=" + ";".join(modules),
        ]
        with (base / (slug + ".log")).open("w") as log:
            rc = subprocess.run(
                command, env=env, stdout=log, stderr=subprocess.STDOUT
            ).returncode
            if rc == 0:
                rc = subprocess.run(
                    ["ninja", "-j4", "-C", str(out)],
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                ).returncode
        rec = dict(family="Zephyr", app=app, board=board, returncode=rc)
        elf = out / "zephyr/zephyr.elf"
        if rc == 0:
            rec.update(
                elf=str(elf.relative_to(work)),
                sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
            )
        print(slug, rc, flush=True)
        return rec

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        records = list(pool.map(build, [(a, b) for a in APPS for b in BOARDS]))
    (work / "zephyr-builds.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
