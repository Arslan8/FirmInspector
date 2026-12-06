"""Check a linked non-returning call and two ways the scheduler could still run."""
import shutil
import subprocess

import pytest

from firminspector.scheduler_startup import blocked_scheduler_call
from firminspector.thumb_sites import Image


@pytest.mark.parametrize("main_guard,stop_guard,blocked", [
    ("", "", True),
    ("cbz r0, start", "", False),
    ("", "cbz r0, resume", False),
])
def test_scheduler_call_after_stop(tmp_path, main_guard, stop_guard, blocked):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires Arm GNU embedded compiler")
    asm, elf = tmp_path / "main.s", tmp_path / "main.elf"
    asm.write_text(f"""
.syntax unified
.cpu cortex-m3
.thumb
.text
.global main
.type main,%function
main:
    push {{lr}}
    {main_guard}
    bl prepare
start:
    bl vTaskStartScheduler
    pop {{pc}}
.size main, .-main
.type prepare,%function
.thumb_func
prepare:
    push {{lr}}
    bl halt
    pop {{pc}}
.size prepare, .-prepare
.type halt,%function
.thumb_func
halt:
    {stop_guard}
1:  b 1b
resume:
    bx lr
.size halt, .-halt
.type vTaskStartScheduler,%function
.thumb_func
vTaskStartScheduler:
    bx lr
.size vTaskStartScheduler, .-vTaskStartScheduler
""")
    subprocess.run([cc, "-mthumb", "-mcpu=cortex-m3", "-nostdlib", "-Wl,-e,main", asm, "-o", elf], check=True)
    with elf.open("rb") as stream:
        result = blocked_scheduler_call(Image(stream, {}), "vTaskStartScheduler")
    if blocked:
        assert [step["callee"] for step in result["blocking_calls"]] == ["prepare", "halt"]
        assert result["loop_pc"] != result["site"]
    else:
        assert result is None
