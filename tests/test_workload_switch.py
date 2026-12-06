"""Only a range-checked Thumb dispatch into explicit mapped code can add object sites."""
import shutil
import subprocess

import pytest
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

from firminspector.thumb_sites import Image, decode_function


@pytest.mark.parametrize("guard,alternate,member,expected", [
    ("cmp r0,#1\nbhi done", "", "handler", True),
    ("nop\nnop", "", "handler", False),
    ("cmp r0,#1\nbhi done", "bne dispatch", "handler", False),
    ("cmp r0,#1\nbhi done", "", "fake_call", False),
])
def test_mapped_switch_requires_guard_and_code_boundaries(tmp_path, guard, alternate, member, expected):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires GNU Arm embedded compiler")
    s = tmp_path / "switch.s"
    s.write_text(f"""
.syntax unified
.cpu cortex-m3
.thumb
.text
.global start
.type start,%function
.thumb_func
start:
    push {{lr}}
    {alternate}
    {guard}
dispatch:
    tbb [pc,r0]
table:
    .byte (handler-table)/2, ({member}-table)/2
fake_call:
    .hword 0xf000, 0xf802
handler:
    bl xEventGroupCreate
done:
    pop {{pc}}
.size start, .-start
.global xEventGroupCreate
.type xEventGroupCreate,%function
.thumb_func
xEventGroupCreate:
    bx lr
.size xEventGroupCreate, .-xEventGroupCreate
""")
    elf = tmp_path / "app.elf"
    subprocess.run([cc, "-mthumb", "-mcpu=cortex-m3", "-nostdlib", "-Wl,-e,start", s, "-o", elf], check=True)
    with elf.open("rb") as f:
        image = Image(f, {})
    names = {name: addr for addr, name in image.functions.items()}
    md = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
    md.detail = True
    body, reached, unproven = decode_function(image, md, names["start"])
    assert (names["xEventGroupCreate"] in reached) is expected
    assert bool(image.switch_tables) is expected
    assert unproven is not expected
    assert all(image.code(pc) for pc in body)
