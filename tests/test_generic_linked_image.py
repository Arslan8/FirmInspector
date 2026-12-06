"""Exercise neutral provenance and invalidation on an independently assembled ELF."""
import shutil
import subprocess

import pytest

from firminspector.linked.common.origins import FunctionOrigin
from firminspector.linked.freertos.caller_facts import call_arguments
from firminspector.linked.freertos.discovery.image import load_guest_image
from firminspector.linked.image import LinkedImage


@pytest.fixture
def program(tmp_path):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires Arm GNU embedded compiler")
    assembly = tmp_path / "demo.s"
    assembly.write_text("""
.syntax unified
.thumb
.text
.macro start name
.global \\name
.type \\name,%function
.thumb_func
\\name:
.endm
start caller
  movs r0,#7
  bl base
  bx lr
.size caller,.-caller
start base
  bx lr
.size base,.-base
start clone
  bx lr
.size clone,.-clone
.section .demo.provenance,"",%progbits
.ascii "demo"
""")
    elf = tmp_path / "demo.elf"
    subprocess.run([cc, "-mcpu=cortex-m3", "-mthumb", "-nostdlib",
                    "-Wl,-Ttext=0x10000,-e,caller", assembly, "-o", elf], check=True)
    return elf


def test_provenance_requires_opt_in_and_current_symbols(program):
    ordinary = load_guest_image(program)
    assert not ordinary.origins and not ordinary.copies
    addresses = {fn.name: fn.start for fn in ordinary.funcs}
    base, clone = addresses["base"], addresses["clone"]

    def decode(elf):
        assert elf.get_section_by_name(".demo.provenance").data() == b"demo"
        yield FunctionOrigin("clone", clone, "copy", base, ((base, clone),))
        yield FunctionOrigin("old_name", addresses["caller"], "adapter", base)
        yield FunctionOrigin("clone", base, "copy", clone)

    annotated = load_guest_image(program, origin_provider=decode)
    assert annotated.origins == ((clone, "copy", base),)
    copy, = annotated.copies
    assert copy.entered_at_start and copy.instruction_map == ((base, clone),)


def test_mutable_image_recomputes_facts_after_an_unqualified_edit(program):
    image = LinkedImage(program)
    caller = image.symbol("caller")[0] & ~1
    assert call_arguments(image, caller + 2)["r0"] == 7
    load, = (p for p in image.loads if p["p_vaddr"] <= caller < p["p_vaddr"] + p["p_filesz"])
    offset = load["p_offset"] + caller - load["p_vaddr"]
    assert image.data[offset:offset + 2] == bytes([7, 0x20])
    image.data = image.data[:offset] + bytes([4]) + image.data[offset + 1:]
    image.edits = [(caller, caller + 2)]
    assert call_arguments(image, caller + 2)["r0"] == 4
