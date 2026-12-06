"""ARM machine-code tests for conservative task and synchronization-site recovery."""
import shutil
import hashlib
import subprocess

import pytest
from elftools.elf.elffile import ELFFile

from firminspector.workload import analyze_workload


_SOURCE = """
.syntax unified
.cpu cortex-m3
.thumb
.macro fn label
.global \\label
.type \\label,%function
.thumb_func
\\label:
.endm
.macro endfn label
.size \\label, .-\\label
.endm
.text
fn main
 push {r4,lr}
 sub sp,sp,#8
 movs r4,#2
loop_again:
 movs r2,#1
 strd r2,r4,[sp]
 movs r3,#0
 movs r2,#128
 ldr r1,=label
 ldr r0,=worker
 bl xTaskCreate
 subs r4,#1
 bne loop_again
 cmp r0,#0
 beq low
 movs r3,#5
 b joined
low:
 movs r3,#4
joined:
 str r3,[sp]
 ldr r0,=worker
 bl xTaskCreate
 movs r0,#1
 bl xQueueCreateMutex
 movs r0,#1
 movs r1,#0
 movs r2,#3
 bl xQueueGenericCreate
 movs r2,#0
 bl xQueueGenericCreate
 movs r1,#7
 bl vTaskPrioritySet
 add sp,sp,#8
 pop {r4,pc}
 .ltorg
endfn main
fn xQueueCreateMutex
 push {lr}
 movs r2,#1
 bl xQueueGenericCreate
 pop {pc}
endfn xQueueCreateMutex
fn xQueueGenericCreate
 bx lr
endfn xQueueGenericCreate
fn xTaskCreate
 bx lr
endfn xTaskCreate
fn vTaskPrioritySet
 bx lr
endfn vTaskPrioritySet
fn worker
 bx lr
endfn worker
.section .rodata
label: .asciz "Worker"
"""


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    compiler, strip = (shutil.which(n) for n in ("arm-none-eabi-gcc", "arm-none-eabi-strip"))
    if not compiler or not strip:
        pytest.skip("Cortex-M assembly tests require GNU Arm embedded tools")
    work = tmp_path_factory.mktemp("workload")
    source, exe, stripped = (work / n for n in ("tasks.s", "tasks.elf", "stripped.elf"))
    source.write_text(_SOURCE)
    subprocess.run([compiler, "-mthumb", "-mcpu=cortex-m3", "-nostdlib", "-Wl,-Ttext=0x10000,-e,main",
                    source, "-o", exe], check=True)
    subprocess.run([strip, "--strip-all", "-o", stripped, exe], check=True)
    # This unit test isolates the stripped instruction analysis. RTOS API
    # identification on held-out firmware is evaluated separately by the corpus.
    with exe.open("rb") as stream:
        syms = ELFFile(stream).get_section_by_name(".symtab")
        apis = {s["st_value"] & ~1: s.name for s in syms.iter_symbols() if s.name.startswith(("xQueue", "xTask", "vTaskPriority"))}
    return exe, stripped, apis


def test_input_hash_and_workload_survive_concurrent_file_replacement(program, tmp_path, monkeypatch):
    from firminspector import inspection

    path = tmp_path / "current.elf"
    original = program[0].read_bytes()
    path.write_bytes(original)
    identify = inspection.identify

    def replace_input(image, matches):
        result = identify(image, matches)
        path.write_bytes(b"new build")
        return result

    monkeypatch.setattr(inspection, "identify", replace_input)
    report = inspection.inspect(path)
    assert report["input"]["sha256"] == hashlib.sha256(original).hexdigest()
    assert report["workload"]["task_site_count"] == 2


@pytest.mark.parametrize("strip", [False, True])
def test_loop_branch_meet_and_nested_api(program, strip):
    exe, stripped, apis = program
    profile = analyze_workload(stripped if strip else exe, apis if strip else {}, "FreeRTOS")
    assert profile["coverage"] == "identified_direct_api_sites"
    assert profile["task_site_count"] == 2
    first, second = profile["tasks"]
    assert first["name"] == "Worker" and first["priority"] == 1
    assert first["entry"] == second["entry"] and first["entry"] is not None
    assert second["priority"] is None
    assert profile["runtime_task_count"] is None and profile["runtime_semaphore_count"] is None
    assert profile["observed_same_initial_priority"] is None
    assert [s["kind"] for s in profile["semaphores"]] == ["mutex", "binary"]
    assert [s["kind"] for s in profile["queues"]] == ["queue"]
    assert [s["new_priority"] for s in profile["priority_change_sites"]] == [7]


def test_cli_exports_one_html_directly_from_elf(program, tmp_path):
    from firminspector.cli import main
    output = tmp_path / "workload.html"
    assert main(["inspect", str(program[0]), "-o", str(output)]) == 0
    assert list(tmp_path.iterdir()) == [output]
    html = output.read_text()
    assert '<section id="graph-view"' in html and '<section id="workload-view"' in html
    assert hashlib.sha256(program[0].read_bytes()).hexdigest() in html


def test_stripped_without_api_anchors_abstains(program):
    result = analyze_workload(program[1], {}, "FreeRTOS")
    assert result["coverage"] == "no_identified_creation_api"
    assert result["task_site_count"] is None and result["semaphore_site_count"] is None


def test_zephyr_dynamic_priority_and_semaphore_limit(tmp_path):
    compiler = shutil.which("arm-none-eabi-gcc")
    if not compiler:
        pytest.skip("requires GNU Arm embedded tools")
    source, exe = tmp_path / "zephyr.s", tmp_path / "zephyr.elf"
    source.write_text(_SOURCE.split("fn main", 1)[0] + """
fn main
 push {r4,lr}
 sub sp,sp,#24
 movs r1,#0
 mvn r0,r1
 strd r0,r1,[sp,#12]
 ldr r3,=worker
 bl z_impl_k_thread_create
 movs r2,#1
 bl z_impl_k_sem_init
 movs r2,#4
 bl z_impl_k_sem_init
 add sp,sp,#24
 pop {r4,pc}
 .ltorg
endfn main
fn z_impl_k_sem_init
 bx lr
endfn z_impl_k_sem_init
fn z_impl_k_thread_create
 bx lr
endfn z_impl_k_thread_create
fn worker
 bx lr
endfn worker
""")
    subprocess.run([compiler, "-mthumb", "-mcpu=cortex-m3", "-nostdlib", "-Wl,-Ttext=0x10000,-e,main",
                    source, "-o", exe], check=True)
    profile = analyze_workload(exe, {}, "Zephyr")
    assert [(t["entry_name"], t["priority"]) for t in profile["tasks"]] == [("worker", -1)]
    assert [s["kind"] for s in profile["semaphores"]] == ["binary", "counting"]
