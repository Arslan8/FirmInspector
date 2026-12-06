"""Link unmodified FreeRTOS/Demo/Common/Minimal application modules on MPS2.

The harness supplies board hooks and invokes one upstream application start
function, then starts the scheduler. The matrix reuses kernel objects per
compiler optimization level. Build failures remain visible in the manifest.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

STARTS = {
    "AbortDelay": "vCreateAbortDelayTasks()",
    "BlockQ": "vStartBlockingQueueTasks(2)",
    "EventGroupsDemo": "vStartEventGroupTasks()",
    "GenQTest": "vStartGenericQueueTasks(2)",
    "IntSemTest": "vStartInterruptSemaphoreTasks()",
    "MessageBufferDemo": "vStartMessageBufferTasks(256)",
    "PollQ": "vStartPolledQueueTasks(2)",
    "QPeek": "vStartQueuePeekTasks()",
    "QueueOverwrite": "vStartQueueOverwriteTask(2)",
    "QueueSet": "vStartQueueSetTasks()",
    "QueueSetPolling": "vStartQueueSetPollingTask()",
    "StaticAllocation": "vStartStaticallyAllocatedTasks()",
    "StreamBufferDemo": "vStartStreamBufferTasks()",
    "StreamBufferInterrupt": "vStartStreamBufferInterruptDemo()",
    "TaskNotify": "vStartTaskNotifyTask()",
    "TaskNotifyArray": "vStartTaskNotifyArrayTask()",
    "TimerDemo": "vStartTimerDemoTask(50)",
    "blocktim": "vCreateBlockTimeTasks()",
    "countsem": "vStartCountingSemaphoreTasks()",
    "death": "vCreateSuicidalTasks(2)",
    "dynamic": "vStartDynamicPriorityTasks()",
    "flop": "vStartMathTasks(2)",
    "integer": "vStartIntegerMathTasks(2)",
    "recmutex": "vStartRecursiveMutexTasks()",
    "semtest": "vStartSemaphoreTasks(2)",
    "sp_flop": "vStartMathTasks(2)",
}
HOOKS = """
#include "FreeRTOS.h"
#include "task.h"
void vApplicationTickHook(void) {}
void vApplicationMallocFailedHook(void) { for (;;) {} }
void vApplicationStackOverflowHook(TaskHandle_t task, char *name) { for (;;) {} }
void vApplicationGetIdleTaskMemory(StaticTask_t **task, StackType_t **stk,
                                    configSTACK_DEPTH_TYPE *sz) {
    static StaticTask_t idle;
    static StackType_t stack[configMINIMAL_STACK_SIZE];
    *task = &idle; *stk = stack; *sz = configMINIMAL_STACK_SIZE;
}
void vApplicationGetTimerTaskMemory(StaticTask_t **task, StackType_t **stk,
                                     configSTACK_DEPTH_TYPE *sz) {
    static StaticTask_t timer;
    static StackType_t stack[configTIMER_TASK_STACK_DEPTH];
    *task = &timer; *stk = stack; *sz = configTIMER_TASK_STACK_DEPTH;
}
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "freertos", "fastdyn"):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    work, fr, fastdyn = [x.resolve() for x in (args.work, args.freertos, args.fastdyn)]
    platform = fastdyn / "tools/trebuchet/firmware/compute"
    kernel = fr / "FreeRTOS/Source"
    common = fr / "FreeRTOS/Demo/Common"
    out = work / "freertos-build"
    out.mkdir(exist_ok=True)
    # The board-specific configuration has tracing disabled. Avoid the external
    # TraceRecorder library, which otherwise gets included unconditionally.
    cfg = (
        (platform / "FreeRTOSConfig.h")
        .read_text()
        .replace('#include "trcRecorder.h"', "")
    )
    (out / "FreeRTOSConfig.h").write_text(cfg)
    (out / "hooks.c").write_text(HOOKS)
    sources = [
        kernel / f
        for f in (
            "tasks.c",
            "list.c",
            "queue.c",
            "timers.c",
            "event_groups.c",
            "stream_buffer.c",
            "portable/MemMang/heap_4.c",
            "portable/GCC/ARM_CM3/port.c",
        )
    ]
    sources.extend([out / "hooks.c", platform / "gcc/startup_gcc.c"])
    records = []
    profiles = [("O0", "O0", {}, STARTS), ("O2", "O2", {}, STARTS)]
    # Independent configuration sensitivity cohort. Each uses the same two
    # upstream demos and varies settings supplied to the kernel and application.
    for i, (priorities, width, length, kib, timers) in enumerate(
        [(5, 1, 8, 48, 0), (12, 0, 20, 80, 1), (16, 0, 24, 96, 0)]
    ):
        macros = {
            "configMAX_PRIORITIES": priorities,
            "configUSE_16_BIT_TICKS": width,
            "configMAX_TASK_NAME_LEN": length,
            "configTOTAL_HEAP_SIZE": 1024 * kib,
            "configUSE_TIMERS": timers,
            "INCLUDE_xTimerPendFunctionCall": timers,
        }
        selected = {k: STARTS[k] for k in ("integer", "BlockQ")}
        profiles.append((f"O2-cfg{i + 1}", "O2", macros, selected))
    for label, opt, macros, selected in profiles:
        lib = out / label
        lib.mkdir(exist_ok=True)
        custom = cfg
        for key, value in macros.items():
            custom = re.sub(
                r"(?m)^(#define\s+" + key + r"\s+).*$",
                lambda m: m[1] + str(value),
                custom,
            )
        (lib / "FreeRTOSConfig.h").write_text(custom)
        flags = [
            "arm-none-eabi-gcc",
            "-mcpu=cortex-m3",
            "-mthumb",
            "-ffreestanding",
            "-g3",
            "-" + opt,
            "-ffunction-sections",
            "-fdata-sections",
            "-I" + str(lib),
            "-I" + str(common / "include"),
            "-I" + str(kernel / "include"),
            "-I" + str(kernel / "portable/GCC/ARM_CM3"),
        ]

        def compile_file(src):
            obj = lib / (src.stem + ".o")
            subprocess.run(flags + ["-c", str(src), "-o", str(obj)], check=True)
            return obj

        with ThreadPoolExecutor(max_workers=6) as pool:
            objects = list(pool.map(compile_file, sources))

        def build(item):
            name, start = item
            root = lib / name
            root.mkdir(exist_ok=True)
            src = common / "Minimal" / (name + ".c")
            main = root / "main.c"
            main.write_text(
                '#include "FreeRTOS.h"\n#include "task.h"\n#include "'
                + ("flop" if name == "sp_flop" else name)
                + '.h"\nint main(void){ '
                + start
                + "; vTaskStartScheduler(); for (;;) {} }\n"
            )
            elf = root / "app.elf"
            cmd = flags + [
                str(src),
                str(main),
                *map(str, objects),
                "-T",
                str(platform / "gcc/mps2_m3.ld"),
                "-Wl,--gc-sections",
                "-nostartfiles",
                "--specs=nano.specs",
                "--specs=nosys.specs",
                "-lm",
                "-o",
                str(elf),
            ]
            with (root / "build.log").open("w") as log:
                rc = subprocess.run(
                    cmd, stdout=log, stderr=subprocess.STDOUT
                ).returncode
            rec = dict(
                app=name, family="FreeRTOS", opt=label, macros=macros, returncode=rc
            )
            if not rc:
                rec.update(elf=str(elf.relative_to(work)), sha256=sha(elf))
            print(name, opt, rc, flush=True)
            return rec

        with ThreadPoolExecutor(max_workers=6) as pool:
            records.extend(pool.map(build, selected.items()))
    (work / "freertos-builds.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
