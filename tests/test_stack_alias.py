"""Call arguments survive a known separate data write on an ordinary Thumb stack."""
import shutil
import subprocess

import pytest

from firminspector.workload import analyze_workload


@pytest.mark.parametrize(("destination", "storage", "expected"), [
    ("ldr r1, =storage", ".space 4", 3),
    # Word-sized STT_OBJECT in a larger section.
    ("ldr r1, =storage", ".type storage,%object\n.size storage,4\n.space 64", 3),
    # A scalar symbol aliased into a larger object that could host a stack.
    ("ldr r1, =storage", ".type storage,%object\n.size storage,4\n"
                         "backing:\n.type backing,%object\n.size backing,64\n.space 64", None),
    ("ldr r1, =storage", ".space 64", None),
    ("mov r1, sp", ".space 4", None),          # The register aliases the argument.
    ("mov r1, r3", ".space 4", None),          # Unknown caller-supplied pointer.
    ("ldr r1, =storage+2", ".space 4", None),  # Write extends outside the object.
    ("cmp r0,#0\nbeq 1f\nldr r1, =storage\n1:", ".space 4", None),
])
def test_stack_priority_across_store(tmp_path, destination, storage, expected):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires GNU Arm embedded tools")
    src = tmp_path / "call.s"
    src.write_text(f"""
.syntax unified
.thumb
.cpu cortex-m3
.text
.global main
.type main,%function
main:
    push {{r4,lr}}
    sub sp,#8
    movs r4,#3
    str r4,[sp]
    {destination}
    str r2,[r1]
    bl xTaskCreate
    add sp,#8
    pop {{r4,pc}}
.size main,.-main
.ltorg
.thumb_func
.global xTaskCreate
.type xTaskCreate,%function
xTaskCreate:
    bx lr
.size xTaskCreate,.-xTaskCreate
.section .control_word,"aw",%nobits
.balign 4
storage:
    {storage}
""")
    exe = tmp_path / "call.elf"
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib",
                    "-Wl,-e,main", src, "-o", exe], check=True)
    task, = analyze_workload(exe, {}, "FreeRTOS")["tasks"]
    assert task["priority"] == expected
