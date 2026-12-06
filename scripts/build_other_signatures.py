"""Create RIOT and ChibiOS kernel hashes from designated non-evaluation builds."""
import argparse
import json
from pathlib import Path
import subprocess

from build_signatures import patterns


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("family",choices=("RIOT","ChibiOS"))
    parser.add_argument("source",type=Path)
    parser.add_argument("-o","--output",type=Path,required=True)
    args=parser.parse_args()
    src=args.source.resolve()
    if args.family=="RIOT":
        app=src/"tests/core/thread_basic"
        subprocess.run(["make","-j4","-C",app,"BOARD=nucleo-f401re"],check=True)
        objects=list((app/"bin/nucleo-f401re/core").glob("*.o"))
        prefixes=("thread_","sched_","mutex_","core_init")
    else:
        app=src/"demos/STM32/RT-STM32F103-MAPLEMINI"
        subprocess.run(["make","-j4","-C",app,"USE_LTO=no","BUILDDIR=build-firminspector","DEPDIR=.dep-firminspector"],check=True)
        objects=list(app.glob("build-firminspector/**/ch*.o"))
        prefixes=("chSch","chThd","chSem","chSys","chMtx")
    funcs={}
    for obj in sorted(objects):
        for row in patterns(obj,prefixes=prefixes):
            funcs[row["name"],row["sha256"]]=row
    if not funcs:
        raise ValueError("missing kernel reference objects")
    commit=subprocess.check_output(["git","-C",src,"rev-parse","HEAD"],text=True).strip()
    pack=dict(format="firminspector-thumb-rel-v1",source=args.family+"@"+commit,
              functions=[funcs[k] for k in sorted(funcs)])
    args.output.write_text(json.dumps(pack,separators=(",",":"))+"\n")
if __name__=="__main__":
    main()
