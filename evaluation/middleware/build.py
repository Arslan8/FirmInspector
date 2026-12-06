"""Build the upstream ThreadX Cortex-M3 example and a declared regression workload subset."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import json

REV = "06dabb0ad0403f59889ce85eeb3d48dbd9d3759b"
TESTS = """block_memory_basic block_memory_suspension byte_memory_basic byte_memory_suspension
event_flag_basic event_flag_suspension mutex_basic mutex_suspension_timeout queue_basic_one_word
queue_empty_suspension queue_full_suspension semaphore_basic semaphore_timeout
thread_basic_execution thread_basic_time_slice thread_delayed_suspension thread_multiple_suspension
thread_preemption_change thread_simple_sleep thread_simple_suspend""".split()
HARNESS = """#include "tx_api.h"
VOID (*test_isr_dispatch)(VOID);
void test_control_return(UINT status) { (void)status; for (;;) {} }
int main(void) { tx_kernel_enter(); }
"""
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("output",type=Path)
    args=ap.parse_args()
    src=args.source.resolve(); out=args.output.resolve();out.mkdir(exist_ok=True,parents=True)
    if subprocess.check_output(["git","-C",src,"rev-parse","HEAD"],text=True).strip()!=REV:
        raise ValueError("wrong upstream revision")
    compiler="arm-none-eabi-gcc"
    port=src/"ports/cortex_m3/gnu"
    ex=port/"example_build"
    flags=["-g", "-O0", "-mcpu=cortex-m3","-mthumb","-I"+str(src/"common/inc"),"-I"+str(port/"inc")]
    kernel=[(ex/line.split()[-1]).resolve() for line in (ex/"build_threadx.bat").read_text().splitlines()
            if line.startswith("arm-none-eabi-gcc -c")]
    def compile_one(p):
        dest=out/(p.stem+".o")
        subprocess.run([compiler,*flags,"-c",p,"-o",dest],check=True,capture_output=True)
        return dest
    with ThreadPoolExecutor(max_workers=12) as pool:
        objects=list(pool.map(compile_one,kernel))
    subprocess.run(["arm-none-eabi-ar","rcs",out/"threadx.a",*objects],check=True)
    startup=[compile_one(ex/n) for n in ("cortexm3_vectors.S","cortexm3_crt0.S","tx_initialize_low_level.S")]
    harness=out/"harness.c";harness.write_text(HARNESS)
    test_obj=compile_one(harness)
    def build(key):
        app=ex/"sample_threadx.c" if key=="sample_threadx" else src/f"test/tx/regression/threadx_{key}_test.c"
        image=out/(key+".elf"); extra=[] if key=="sample_threadx" else [test_obj]
        command=[compiler,*flags,"-DCTEST","-Dtest_application_define=tx_application_define",
                 "-DTEST_STACK_SIZE_PRINTF=6144","-DTEST_STACK_SIZE=6144", "-T",ex/"sample_threadx.ld",
                 "-ereset_handler","-Wl,--defsym=end=__RAM_segment_used_end__","-nostartfiles","--specs=nosys.specs",*startup,*extra,app,out/"threadx.a","-o",image]
        run=subprocess.run(command,capture_output=True,text=True)
        row=dict(app=key,source=app.relative_to(src).as_posix(),returncode=run.returncode)
        if run.returncode:
            row["reason"]="\n".join((run.stderr+run.stdout).splitlines()[-12:])
        else:
            row["image"]=image.name
        return row
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(build,["sample_threadx",*TESTS]))
    (out/"builds.json").write_text(json.dumps(results,indent=2)+"\n")
    print([(r["app"],r["returncode"]) for r in results])
if __name__=="__main__":
    main()
