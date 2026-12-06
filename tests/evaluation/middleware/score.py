"""Evaluate frozen FirmInspector on post-development ThreadX workload images."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import subprocess

from firminspector import inspect_firmware

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("build",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--gdb",default="gdb-multiarch")
    cli.add_argument("--qemu",default="qemu-system-arm")
    args=cli.parse_args()
    here=Path(__file__).resolve().parent
    spec=importlib.util.spec_from_file_location("census_run", here.parent/"census/run.py")
    runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
    def score(row):
        row=dict(row)
        if row["returncode"]:
            return row
        path=(args.build/row["image"]).resolve()
        stripped=path.with_suffix(".stripped")
        subprocess.run(["arm-none-eabi-strip","--strip-all","-o",stripped,path],check=True)
        modes={}
        for mode,image in (("original",path),("stripped",stripped)):
            doc=inspect_firmware(image)
            w=doc["workload"]
            modes[mode]=dict(family=doc["rtos"]["family"],identification_evidence=doc["rtos"]["evidence"],sha256=doc["input"]["sha256"],
                tasks=[{key:t.get(key) for key in ("site","api","caller","name","priority")} for t in w["tasks"]],
                semaphores=[{key:t.get(key) for key in ("site","kind","caller")} for t in w["semaphores"]],
                coverage=w["coverage"])
        row["inference"]=modes
        snapshot=runner.snapshot(path,args.gdb,args.qemu,here/"created.gdb.py")
        row["snapshot"]=snapshot
        if snapshot["complete"]:
            regs=snapshot["registries"]
            for mode,inf in modes.items():
                predicted=Counter((t["name"],t["priority"]) for t in inf["tasks"] if t["name"] and t["priority"] is not None)
                live=Counter((t["name"],t["priority"]) for t in regs["thread"])
                app_live=Counter((t["name"],t["priority"]) for t in regs["thread"] if t["name"] != "System Timer Thread")
                handles=Counter(row["kind"] for row in inf["semaphores"])
                inf["paired"]=dict(application_live=sum(app_live.values()),application_matched=sum((app_live & predicted).values()),
                                   registered_semaphores=len(regs["semaphore"]), registered_mutexes=len(regs["mutex"]),
                                   direct_semaphore_sites=handles["counting"],direct_mutex_sites=handles["mutex"],
                                   known_name_and_priority=sum(predicted.values()),
                                   live_threads=sum(live.values()), matched=sum((live & predicted).values()),
                                   exact_multiset=(predicted==live and len(inf["tasks"])==sum(live.values())))
        return row
    builds=json.loads((args.build/"builds.json").read_text())
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(score,builds))
    valid=[r for r in rows if "inference" in r]
    scoreable=[r for r in valid if r["snapshot"]["complete"]]
    summary={"declared":len(rows),"linked":len(valid),"complete_censuses":len(scoreable)}
    for mode in ("original","stripped"):
        profiles=[r["inference"][mode] for r in valid]
        scored=[r["inference"][mode]["paired"] for r in scoreable]
        summary[mode]=dict(family_correct=sum(p["family"]=="ThreadX" for p in profiles),
                           family_unknown=sum(p["family"] is None for p in profiles),
                           known=sum(s["known_name_and_priority"] for s in scored),
                           matched=sum(s["matched"] for s in scored),
                           application_live=sum(s["application_live"] for s in scored),
                           application_matched=sum(s["application_matched"] for s in scored),
                           live_semaphores=sum(s["registered_semaphores"] for s in scored),
                           live_mutexes=sum(s["registered_mutexes"] for s in scored),
                           live=sum(s["live_threads"] for s in scored),exact_images=sum(s["exact_multiset"] for s in scored))
    doc=dict(source_commit="06dabb0ad0403f59889ce85eeb3d48dbd9d3759b",summary=summary,rows=rows)
    args.output.write_text(json.dumps(doc,indent=2)+"\n")
    print(json.dumps(summary))
if __name__=="__main__":
    main()
