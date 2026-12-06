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


@pytest.mark.parametrize(("r9_use", "address", "predicated", "expected"), [
    (0, 0x20000104, False, "binary"),   # callee-saved r9; [SP] and word differ modulo eight
    (1, 0x20000104, False, "unknown"),  # platform-specific r9 must not carry a fact past BL
    (0, 0x20000100, False, "unknown"),  # possible overlap with the outgoing argument
    (0, 0x20000104, True, "unknown"),   # no unconditional public-call alignment witness
])
def test_preserved_argument_to_static_queue(tmp_path, r9_use, address, predicated, expected):
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires GNU Arm embedded tools")
    src = tmp_path / "call.s"
    call = "cmp r0,#0\n it eq\n bleq xQueueGenericCreateStatic" if predicated else "bl xQueueGenericCreateStatic"
    src.write_text(f"""
.syntax unified
.thumb
.cpu cortex-m3
.eabi_attribute 14, {r9_use}
.text
.global main
.type main,%function
.thumb_func
main:
    push {{r4,r5,r9,lr}}
    sub sp,#8
    mov r0,sp
    mov.w r9,#3
    bl other
    ubfx r4,r0,#0,#3
    umull r4,r5,r0,r1
    mls r4,r0,r1,r2
    ldr r1,=storage
    str r9,[sp]
    str r0,[r1]
    mov r3,r2
    {call}
    add sp,#8
    pop {{r4,r5,r9,pc}}
.size main,.-main
.ltorg
.thumb_func
.type other,%function
other:
    bx lr
.size other,.-other
.thumb_func
.global xQueueGenericCreateStatic
.type xQueueGenericCreateStatic,%function
xQueueGenericCreateStatic:
    bx lr
.size xQueueGenericCreateStatic,.-xQueueGenericCreateStatic
.section .fixtureword,"aw",%nobits
.balign 4
storage:
    .space 4
""")
    image = tmp_path / "call.elf"
    subprocess.run([cc, "-mthumb", "-mcpu=cortex-m3", "-nostdlib", "-Wl,-e,main",
                    f"-Wl,--section-start=.fixtureword={address:#x}", src, "-o", image], check=True)
    record, = analyze_workload(image, {}, "FreeRTOS")["object_graph"]["objects"]
    assert record["kind"] == expected
