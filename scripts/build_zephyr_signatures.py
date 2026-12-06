"""Compile an independent Zephyr library and export a kernel-only signature pack."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from build_signatures import patterns


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("zephyr", type=Path)
    p.add_argument("build", type=Path)
    p.add_argument("--cmsis",type=Path,required=True)
    p.add_argument("-o","--output",type=Path,required=True)
    a=p.parse_args()
    source=a.zephyr.resolve()
    build=a.build.resolve()
    ref=Path(__file__).with_name("zephyr-reference")
    env=dict(os.environ,ZEPHYR_BASE=str(source),ZEPHYR_TOOLCHAIN_VARIANT="cross-compile",
             CROSS_COMPILE="/usr/bin/arm-none-eabi-")
    subprocess.run(["cmake","-GNinja","-S",ref,"-B",build,"-DBOARD=mps2/an385",
                    "-DSYSROOT_DIR=/usr/lib/arm-none-eabi","-DZEPHYR_MODULES="+str(a.cmsis.resolve())],
                   env=env,check=True)
    subprocess.run(["cmake","--build",build,"--target","kernel","-j4"],env=env,check=True)
    funcs={}
    for obj in sorted((build/"zephyr/kernel").rglob("*.obj")):
        for row in patterns(obj,prefixes=("z_", "k_")):
            funcs[row["name"],row["sha256"]]=row
    if not funcs:
        raise ValueError("no matching Zephyr kernel objects")
    commit=subprocess.check_output(["git","-C",source,"rev-parse","HEAD"],text=True).strip()
    config=hashlib.sha256((build/"zephyr/.config").read_bytes()).hexdigest()
    a.output.write_text(json.dumps(dict(format="firminspector-thumb-rel-v1",source="Zephyr@"+commit,
                    sdk_config_sha256=config,functions=[funcs[k] for k in sorted(funcs)]),separators=(",",":"))+"\n")
if __name__=="__main__":
    main()
