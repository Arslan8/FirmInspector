"""Executable Thumb fixtures for the scope and boundaries of caller-derived facts."""
import shutil
import subprocess

import pytest

from firminspector.workload import analyze_workload


@pytest.mark.parametrize(("later_call", "address_taken", "before_call", "expected"), [
    ("movs r0, #3\n bl wrapper", False, "movs r0,#1", 3),
    ("movs r0, #4\n bl wrapper", False, "movs r0,#1", None),
    ("", True, "movs r0,#1", None),
    ("", False, "add r0,r7,#4", None),
])
def test_forwarded_stack_word_across_wrapper(tmp_path, later_call, address_taken, before_call, expected):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires Arm GNU embedded compiler")
    source = r"""
    .syntax unified
    .thumb
    .cpu cortex-m3
    .macro fn n
    .global \n
    .type \n,%function
    .thumb_func
    \n:
    .endm
    .macro endfn n
    .size \n,.-\n
    .endm
    .text
    fn main
    push {r4,lr}
    movs r0,#3
    bl bridge
    LATER
    pop {r4,pc}
    endfn main
    fn bridge
    b.w wrapper
    endfn bridge
    fn wrapper
    push {r7,lr}
    sub sp,#16
    add r7,sp,#8
    str r0,[r7,#4]
    BEFORE_CALL
    bl xQueueGenericCreate
    ldr r0,[r7,#4]
    str r0,[sp]
    bl xTaskCreate
    add sp,#16
    pop {r7,pc}
    endfn wrapper
    fn xTaskCreate
    bx lr
    endfn xTaskCreate
    fn xQueueGenericCreate
    bx lr
    endfn xQueueGenericCreate
    """.replace("LATER", later_call).replace("BEFORE_CALL", before_call)
    if address_taken:
        source += '.section .rodata\n .word wrapper\n'
    src, out = tmp_path / "calls.s", tmp_path / "app.elf"
    src.write_text(source)
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib",
                    "-Wl,-Ttext=0x10000,-e,main", src, "-o", out], check=True)
    task, = analyze_workload(out, {}, "FreeRTOS")["tasks"]
    assert task["priority"] == expected
    if expected is not None:
        assert len(task["direct_caller_evidence"]["priority"]) == 3
    else:
        assert "direct_caller_evidence" not in task
