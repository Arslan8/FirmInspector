"""Build held-out FreeRTOS kernel releases with unchanged upstream application modules."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_freertos import HOOKS, STARTS

RELEASES={"V10.4.6":"a4b28e35103d699edf074dfff4835921b481b301",
          "V10.5.1":"def7d2df2b0506d3d249334974f51e427c17a41c",
          "V10.6.2":"18ed8886fe3eed9dbe433a82cdc62ce5dc0315eb",
          "V11.1.0":"dbf70559b27d39c1fdb68dfb9a32140b6a6777a0",
          "V11.2.0":"0adc196d4bd52a2d91102b525b0aafc1e14a2386"}
HOLDOUT={"V10.4.5":"cb0757ee0b8894090b82e75e83942e3c61a32245",
         "V10.5.0":"6f63da20b3c9e1408e7c8007d3427b75878cbd64",
         "V11.0.0":"cc0e0707c0c748713485b870bb980852b210877f",
         "V11.0.1":"0240cd55f20be7100439b606086709b74a105cb1"}
TRANSFER={"V10.4.4":"8de8a9da1aa9b036812a72fdcd7cbdefc2789365",
          "V10.6.0":"fe005419f0d31264059c61a2f043a0b4e0f24076"}
APPS=("integer","semtest","recmutex","BlockQ")


def build(version,root,platform,common):
    base=root/version
    base.mkdir(parents=True,exist_ok=True)
    kernel=base/"kernel"
    if not kernel.is_dir():
        subprocess.run(["git","clone","--quiet","--depth","1","-b",version,
                        "https://github.com/FreeRTOS/FreeRTOS-Kernel.git",kernel],check=True)
    revision=subprocess.check_output(["git","-C",kernel,"rev-parse","HEAD"],text=True).strip()
    if revision!={**RELEASES,**HOLDOUT,**TRANSFER}[version]:raise ValueError(revision)
    (base/"FreeRTOSConfig.h").write_text((platform/"FreeRTOSConfig.h").read_text().replace('#include "trcRecorder.h"',''))
    # The callback's stack-size out parameter changed after V11.0.
    sig=re.search(r"(?m)^\s*void vApplicationGetIdleTaskMemory\s*\(([^;]+)\);",(kernel/"include/task.h").read_text())
    if not sig:
        raise ValueError("unknown kernel idle-memory hook declaration")
    hooks=HOOKS.replace("configSTACK_DEPTH_TYPE *sz","uint32_t *sz") if "uint32_t *" in sig.group(1) else HOOKS
    (base/"hooks.c").write_text(hooks)
    sources=[kernel/f for f in ("tasks.c","list.c","queue.c","timers.c","event_groups.c","stream_buffer.c",
                                 "portable/MemMang/heap_4.c","portable/GCC/ARM_CM3/port.c")]
    sources += [base/"hooks.c",platform/"gcc/startup_gcc.c"]
    reports=[]
    for opt in ("O0","O2"):
        out=base/opt
        out.mkdir(exist_ok=True)
        flags=["arm-none-eabi-gcc","-mcpu=cortex-m3","-mthumb","-ffreestanding","-g3","-"+opt,
               "-ffunction-sections","-fdata-sections","-I"+str(base),"-I"+str(common/"include"),
               "-I"+str(kernel/"include"),"-I"+str(kernel/"portable/GCC/ARM_CM3")]
        objs=[]
        with (out/"build.log").open("w") as log:
            for src in sources:
                obj=out/(src.stem+".o")
                cmd=flags+["-c",str(src),"-o",str(obj)]
                if subprocess.run(cmd,stdout=log,stderr=log).returncode:
                    raise ValueError(f"kernel compilation failed; see {log.name}")
                objs.append(str(obj))
            for name in APPS:
                path=out/name
                path.mkdir(exist_ok=True)
                entry=path/"main.c"
                entry.write_text('#include "FreeRTOS.h"\n#include "task.h"\n#include "'+name+
                                 '.h"\nint main(void){'+STARTS[name]+';vTaskStartScheduler();for(;;){} }\n')
                elf=path/"app.elf"
                cmd=flags+[str(common/"Minimal"/(name+".c")),str(entry),*objs,"-T",str(platform/"gcc/mps2_m3.ld"),
                        "-Wl,--gc-sections","-nostartfiles","--specs=nano.specs","--specs=nosys.specs","-lm","-o",str(elf)]
                rc=subprocess.run(cmd,stdout=log,stderr=log).returncode
                rec=dict(tag=version,revision=revision,app=name,opt=opt,returncode=rc)
                if not rc:
                    rec.update(elf=str(elf.relative_to(root)),sha256=hashlib.sha256(elf.read_bytes()).hexdigest())
                reports.append(rec)
    return reports


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("work","freertos","fastdyn"):p.add_argument(arg,type=Path)
    p.add_argument("--holdout",action="store_true",help="use the four kernel tags held back from the diagnostic cohort")
    p.add_argument("--transfer",action="store_true",help="use untouched tags for optional reference-library comparison")
    a=p.parse_args()
    root=a.work.resolve()
    def execute(tag):
        return build(tag,root,a.fastdyn.resolve()/"tools/trebuchet/firmware/compute",
                     a.freertos.resolve()/"FreeRTOS/Demo/Common")
    with ThreadPoolExecutor(5) as pool:
        results=[r for rows in pool.map(execute, TRANSFER if a.transfer else HOLDOUT if a.holdout else RELEASES) for r in rows]
    (root/"manifest.json").write_text(json.dumps(results,indent=2)+"\n")

if __name__=="__main__":
    main()
