"""A stripped synthetic port exercises the common-initializer and allocation constraints."""
import shutil
import subprocess

import pytest
from elftools.elf.elffile import ELFFile
from firminspector.workload import analyze_workload


SRC = r"""
.syntax unified
.cpu cortex-m3
.thumb
.text
.macro fn n
.type \n,%function
.thumb_func
\n:
.endm
.global main
fn main
 push {r4,lr}
 sub sp,#8
 movs r0,#2
 str r0,[sp]
 bl dynamic
 add sp,#8
 pop {r4,pc}
fn anchor
 push {r4,r5,r6,lr}
 sub sp,#24
 ldr r4,[sp,#48]
 ldr r5,[sp,#44]
 str r5,[r4,#32]
 add r6,sp,#16
 str r6,[sp,#4]
 ldr r6,[sp,#40]
 str r6,[sp]
 str r4,[sp,#8]
 bl init
 mov r0,r4
 bl ready
 add sp,#24
 pop {r4,r5,r6,pc}
fn dynamic
 push {r4,r5,r6,r7,r8,r9,lr}
 sub sp,#20
 mov r4,r0
 mov r5,r1
 mov r6,r2
 mov r7,r3
 lsls r0,r2,#2
 bl allocate
 mov r8,r0
 cbz r0,fail
 movs r0,#96
 bl allocate
 mov r9,r0
 GUARD
 str r8,[r9,#FIELD]
 PRIORITY
 str r0,[sp]
 ldr r0,[sp,#52]
 str r0,[sp,#4]
 str r9,[sp,#8]
 mov r0,r4
 mov r1,r5
 mov r2,r6
 mov r3,r7
 bl init
 mov r0,r9
 bl ready
 movs r0,#1
 b done
fail:
 movs r0,#0
done:
 add sp,#20
 pop {r4,r5,r6,r7,r8,r9,pc}
fn allocate
 bx lr
fn init
 bx lr
fn ready
 bx lr
"""


@pytest.mark.parametrize(("priority", "field", "guard", "expect"), [
    ("ldr r0,[sp,#48]", 32, "cbz r0,fail", True),
    ("movs r0,#2", 32, "cbz r0,fail", False),
    ("ldr r0,[sp,#48]", 36, "cbz r0,fail", False),
    ("ldr r0,[sp,#48]", 32, "nop", False),
])
def test_dynamic_constructor_requires_task_abi_and_allocation_flow(tmp_path, priority, field, guard, expect):
    cc, strip = shutil.which("arm-none-eabi-gcc"), shutil.which("arm-none-eabi-strip")
    if not cc or not strip:
        pytest.skip("needs GNU Arm embedded binutils and compiler")
    source, elf, stripped = [tmp_path / n for n in ("port.s", "port.elf", "stripped.elf")]
    source.write_text(SRC.replace("PRIORITY", priority).replace("FIELD", str(field)).replace("GUARD", guard))
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib", "-Wl,-Ttext=0x10000,-e,main",
                    source, "-o", elf], check=True)
    with elf.open("rb") as stream:
        st = ELFFile(stream).get_section_by_name(".symtab")
        addr = {s.name:s["st_value"] & ~1 for s in st.iter_symbols() if s["st_info"]["type"] == "STT_FUNC"}
    subprocess.run([strip, "--strip-all", "-o", stripped, elf], check=True)
    # This test supplies the static seed only. Runtime performs its identification independently.
    profile = analyze_workload(stripped, {addr["anchor"]: "xTaskCreateStatic"}, "FreeRTOS")
    if expect:
        row, = profile["inferred_constructors"]
        assert (row["entry"], row["initializer"], row["ready_list"], row["allocator"]) == tuple(
            addr[n] for n in ("dynamic", "init", "ready", "allocate"))
        task, = profile["tasks"]
        assert task["api"] == "freertos_dynamic_task_constructor" and task["priority"] == 2
    else:
        assert "inferred_constructors" not in profile
        assert profile["tasks"] == []


def test_stripped_root_provenance_and_unreferenced_call_bytes(tmp_path):
    cc, strip = shutil.which("arm-none-eabi-gcc"), shutil.which("arm-none-eabi-strip")
    if not cc or not strip:
        pytest.skip("needs GNU Arm embedded tools")
    src, elf, stripped = [tmp_path / name for name in ("roots.s", "roots.elf", "stripped.elf")]
    src.write_text(SRC.split(".global main")[0] + r"""
.global main
fn main
 push {r4,lr}
 sub sp,#8
 ldr r0,=worker
 bl create
 add sp,#8
 pop {r4,pc}
 .ltorg
fn worker
 push {r4,lr}
 bl create
 pop {r4,pc}
fn driver
 push {r4,lr}
 bl create
 pop {r4,pc}
fn unused_callback
 push {r4,lr}
 pop {r4,pc}
fn create
 bx lr
.balign 4
opaque:
 .short 0x1111
 bl create
.section .rodata
 .balign 4
table:
 .word driver, unused_callback
""")
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib", "-Wl,-Ttext=0x10000,-e,main",
                    src, "-o", elf], check=True)
    with elf.open("rb") as stream:
        st = ELFFile(stream).get_section_by_name(".symtab")
        addr = {s.name:s["st_value"] & ~1 for s in st.iter_symbols() if s.name}
    subprocess.run([strip, "--strip-all", "-o", stripped, elf], check=True)
    tasks = analyze_workload(stripped, {addr['create']: 'xTaskCreate'}, 'FreeRTOS')['tasks']
    by_caller = {t['caller_pc']:t for t in tasks}
    assert len(tasks) == 3 and set(by_caller) == {addr['main'], addr['worker'], addr['driver']}
    assert by_caller[addr['worker']]['discovery_root'] == {
        'kind':'registered_task_entry', 'entry':addr['worker'], 'source':by_caller[addr['main']]['site']}
    assert by_caller[addr['driver']]['discovery_root'] == {
        'kind':'readonly_function_table', 'entry':addr['driver'], 'source':addr['table']}
