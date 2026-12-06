"""Score frozen stripped-Firmware inspection against independent startup observations."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import neutralize, load_digest
from init_oracle import run_one
from firminspector import inspect_firmware


def measure(job):
    row, root, gdb, qemu, packs = job
    elf=root/row["elf"]
    oracle=run_one((row["app"],elf,{row["app"]+".c"},row["opt"]),root,gdb,qemu)
    if not oracle["complete"]:
        raise ValueError(f"startup oracle failed: {row}/{oracle}")
    truth={}
    for e in oracle["calls"]:
        if e["from_application"] and e["kind"] in {"task","binary","counting","recursive_mutex","mutex"}:
            truth.setdefault(e["site"],set()).add((e["kind"],e.get("name"),e.get("priority")))
    modes={}
    with tempfile.TemporaryDirectory() as tmp:
        for mode in (("original","neutral","neutral_extra_sdk") if packs else ("original","neutral")):
            img=elf
            if mode.startswith("neutral"):
                img=Path(tmp)/"unknown.elf"
                subprocess.run(["arm-none-eabi-strip","--strip-all","-o",img,elf],check=True)
                neutralize(img)
                if load_digest(img)!=load_digest(elf):raise ValueError("target memory differs")
            out=inspect_firmware(img,use_dwarf=(mode=="original"), signature_packs=packs if mode=="neutral_extra_sdk" else ())
            w=out["workload"]
            facts={r["site"]:("task",r.get("name"),r.get("priority")) for r in w["tasks"]}
            facts.update({r["site"]:(r.get("kind"),None,None) for r in w["semaphores"]})
            counts=Counter()
            for site, choices in truth.items():
                assert len({e[0] for e in choices}) == 1
                kind=next(iter(choices))[0]
                typ="task" if kind=="task" else "sem"
                counts[typ+"_truth"]+=1
                if site in facts and facts[site][0]==kind:
                    counts[typ+"_site_and_kind"]+=1
                    if typ=="task" and len(choices)==1:
                        item=next(iter(choices))
                        counts["task_comparable"]+=1
                        counts["task_name_and_priority"]+=int(item==facts[site])
            modes[mode]=dict(family=out["rtos"]["family"],signatures=len(out["signature_matches"]),
                             input_sha256=out["input"]["sha256"],counts=dict(counts),
                             predictions_at_observed_sites={site:facts.get(site) for site in truth})
    return dict(**row,modes=modes,truth=oracle)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("builds",type=Path)
    p.add_argument("--jobs",type=int,default=6)
    p.add_argument("--gdb",default="gdb-multiarch")
    p.add_argument("--qemu",default="qemu-system-arm")
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--signatures",type=Path,action="append",default=[])
    a=p.parse_args()
    manifest=json.loads((a.builds/"manifest.json").read_text())
    jobs=[(row,a.builds,a.gdb,a.qemu,a.signatures) for row in manifest if row["returncode"]==0]
    with ProcessPoolExecutor(a.jobs) as pool:
        results=list(pool.map(measure,jobs))
    score={}
    for version in sorted({r["tag"] for r in results}|{"all"}):
        rows=results if version=="all" else [r for r in results if r["tag"]==version]
        score[version]={}
        for mode in results[0]["modes"]:
            counts=sum((Counter(r["modes"][mode]["counts"]) for r in rows),Counter())
            score[version][mode]=dict(images=len(rows),family_correct=sum(r["modes"][mode]["family"]=="FreeRTOS" for r in rows),
                                      **counts)
    a.output.write_text(json.dumps(dict(summary=score,attempted=len(manifest),rows=results),indent=2)+"\n")
    print(json.dumps(score,indent=2))

if __name__=="__main__":
    main()
