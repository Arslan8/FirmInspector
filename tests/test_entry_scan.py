"""The global entry scan on linked Thumb fixtures: what enters code, and when it falls back to the whole image.

``call_arguments`` proves a call's words only when the entry scan bounds
every arrival at the caller. Each fixture links a constant call beside the
construct under test and checks whether the scan stays narrow
(``entries``) and the call keeps its words, or falls back to
``whole_image`` with a named reason. Data that merely equals a code address
(a baud rate, a string) must not abort the scan, and nothing it cannot
resolve may make a word wrong.
"""
import shutil
import subprocess

import pytest

from firminspector.linked.freertos.caller_facts import call_arguments
from firminspector.linked.freertos.literals import read_linked_data
from firminspector.linked.image import LinkedImage
from firminspector.linked.providers import verified_matches

CONTRACT = {"immutable_literals": True, "aapcs_calls": True, "referenced_indirect_targets": True}
LOCAL = {"immutable_literals": True, "aapcs_calls": True}
CONSTANT = {"r1": 0x1234abcd, "r2": 0x1234abcd}
# An unresolved register transfer: only the contract bounds it.
CALLBACK = "ldr r3,[r0,#12]\nblx r3"


# Catalog train 2's rules apply to the six direct-services kernels only
# (``literals.direct_services_kernel``): fixtures link Zephyr's anchors by
# default, and ``kernel=FREERTOS``/``kernel=NO_KERNEL`` check that the other
# images keep catalog train 1's.
ZEPHYR_ANCHORS = {"z_prep_c": "", "z_thread_entry": "", "z_impl_k_thread_abort": ""}
FREERTOS_ANCHORS = {"vTaskStartScheduler": "", "vTaskSuspendAll": "", "xTaskResumeAll": ""}
FREERTOS_TCB = '.global pxCurrentTCB\n.type pxCurrentTCB,%object\npxCurrentTCB: .word 0\n.size pxCurrentTCB, 4\n'
ZEPHYR, FREERTOS, NO_KERNEL = (ZEPHYR_ANCHORS, ""), (FREERTOS_ANCHORS, FREERTOS_TCB), ({}, "")


def build(tmp_path, functions, raw="", *, script=None, cfi=False, kernel=ZEPHYR):
    """Link sized functions (name: body) beside a constant call; return (image, {name: BL sites}, symbols).

    ``kernel`` is (anchor functions, data) that ``verified_matches`` detects.
    """
    if not all(shutil.which(tool) for tool in ("arm-none-eabi-as", "arm-none-eabi-ld")):
        pytest.skip("requires Arm binutils")
    anchors, data = kernel
    if data:
        raw = f"{raw}\n.pushsection .data\n.balign 4\n{data}.popsection\n"
    bodies = {"constant": "movw r1,#0xabcd\nmovt r1,#0x1234\nmov r2,r1\nbl sink", **functions,
              **{name: body for name, body in anchors.items() if name not in functions}, "sink": ""}
    source = [".syntax unified", ".thumb", ".cpu cortex-m3", ".text"]
    if cfi:
        source.append(".cfi_sections .eh_frame")
    for name, body in bodies.items():
        source += [f".global {name}", ".thumb_func", f".type {name},%function", f"{name}:",
                   *([".cfi_startproc"] if cfi else []), body, "bx lr", *([".cfi_endproc"] if cfi else []),
                   f".size {name},.-{name}", ".ltorg"]
    source.append(raw)
    (tmp_path / "fixture.s").write_text("\n".join(source) + "\n")
    subprocess.run(["arm-none-eabi-as", "fixture.s", "-o", "fixture.o"], cwd=tmp_path, check=True)
    link = ["arm-none-eabi-ld", "--emit-relocs", "-e", "constant"]
    if script:
        (tmp_path / "link.ld").write_text(script)
        link += ["-T", "link.ld"]
    else:
        link += ["-Ttext=0x8000"]
    subprocess.run([*link, "fixture.o", "-o", "fixture.elf"], cwd=tmp_path, check=True)
    image = LinkedImage(tmp_path / "fixture.elf")
    image.scans = []
    image.record_entry_scan = lambda options, scan: image.scans.append(scan)
    symbols = {name: min(row[0] for row in rows) & ~1 for name, rows in image.symbols.items()}
    sites = {}
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
    decoder = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
    for name in bodies:
        address, size = image.symbol(name)
        address &= ~1
        sites[name] = [ins.address for ins in decoder.disasm(image.read(address, size), address)
                       if ins.mnemonic == "bl"]
    return image, sites, symbols


def facts(image, pc, **options):
    image._service_caller_facts = None
    return call_arguments(image, pc, **options)


def scan(image):
    return image.scans[-1]


# movw r4,#0x487 has the second halfword 0x4487, ADD PC,R0: an arithmetic
# write to PC in the stream that starts inside the instruction.
TARGET = {"target": "movw r4,#0x487\nmovs r1,#7\nbl sink"}


def _inside_target(tmp_path, word):
    """Link TARGET with a .rodata word naming target+2; ``word`` formats the address as source."""
    first, _, symbols = build(tmp_path / "probe", TARGET)
    address = symbols["target"] + 2
    raw = f".pushsection .rodata\n.balign 4\n.word {word(address)}\n.popsection"
    return build(tmp_path, TARGET, raw)


@pytest.fixture
def probe_dir(tmp_path):
    (tmp_path / "probe").mkdir()
    return tmp_path


def test_unrelocated_data_word_inside_an_instruction_is_data_under_the_contract(probe_dir):
    """NuttX's g_baud_table holds 38400 = 0x9600, inside an LDR.W PC: a number, not a code reference."""
    image, sites, _ = _inside_target(probe_dir, lambda address: hex(address + 1))
    # Without the contract the word may be a numeric code pointer: the stream
    # inside the MOVW writes PC by arithmetic, so the scan names everything.
    assert facts(image, sites["constant"][0], **LOCAL) == {}
    assert scan(image)["mode"] == "whole_image"
    assert scan(image)["reason"].startswith("mid_instruction_transfer@")
    # Under it the link's relocations are complete; the unrelocated word is data.
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    assert scan(image)["mode"] == "entries" and scan(image)["narrowing"] == "allowed"


def test_relocated_word_inside_an_instruction_still_enters_it(probe_dir):
    """A relocated reference is a code pointer: its stream is followed, and its PC arithmetic is bounded."""
    image, sites, symbols = _inside_target(probe_dir, lambda address: "target+3")
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    assert scan(image)["mode"] == "entries"
    # ADD PC,R0 would form a code address by arithmetic, which the contract rules out.
    assert symbols["target"] + 2 in scan(image)["admitted"]
    # Without the contract that stream may jump anywhere.
    assert facts(image, sites["constant"][0], **LOCAL) == {}
    assert scan(image)["reason"].startswith("mid_instruction_transfer@")


def test_unproven_word_at_an_instruction_start_is_data_until_the_narrowing_is_withdrawn(tmp_path):
    """A string or number equal to an instruction start enters it only when the narrowing does not hold."""
    (tmp_path / "probe").mkdir()
    _, _, symbols = build(tmp_path / "probe", {})
    middle = symbols["constant"] + 8  # mov r2,r1 after the MOVW/MOVT pair
    raw = f".pushsection .rodata\n.balign 4\n.word {middle + 1:#x}\n.popsection"
    image, sites, _ = build(tmp_path, {"dispatch": CALLBACK}, raw)
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    assert scan(image)["mode"] == "entries" and scan(image)["narrowing"] == "allowed"
    # PC-relative arithmetic in sized code refuses the narrowing before any word is deferred.
    (tmp_path / "pic").mkdir()
    image, sites, _ = build(tmp_path / "pic", {"pic": "add r2,pc"}, raw)
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["narrowing"].startswith("pc_relative_arithmetic@")


@pytest.mark.parametrize("reference", [
    ".pushsection .rodata\n.balign 4\n.word constant+9\n.popsection",    # a relocated data word
    None,                                                                    # a relocated MOVW/MOVT pair, stored
])
def test_relocated_reference_to_an_instruction_start_is_an_entry(tmp_path, reference):
    """A symbol plus an offset names code with no symbol (mov r2,r1 inside ``constant``): the link relocates it."""
    functions = {"dispatch": CALLBACK}
    raw = reference or ""
    if reference is None:
        functions["store"] = "movw r3,#:lower16:(constant+9)\nmovt r3,#:upper16:(constant+9)\nstr r3,[r0]"
    image, sites, symbols = build(tmp_path, functions, raw)
    assert not any(address & ~1 == symbols["constant"] + 8 for rows in image.symbols.values()
                   for address, _, _ in rows)
    # Entered at mov r2,r1, R1 is unknown at the call; the narrowing still holds.
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["mode"] == "entries" and scan(image)["narrowing"] == "allowed"


def test_withdrawn_narrowing_restores_the_deferred_words(tmp_path):
    """Code-address arithmetic found after the data words were deferred makes them entries again."""
    (tmp_path / "probe").mkdir()
    _, _, symbols = build(tmp_path / "probe", {})
    middle = symbols["constant"] + 8  # mov r2,r1 after the MOVW/MOVT pair
    raw = f".pushsection .rodata\n.balign 4\n.word {middle + 1:#x}\n.popsection"
    arithmetic = "push {r4, r6, lr}\nldr r6,=sink+1\nbl sink\nsubs r6,r6,r0\nstr r6,[r4]\npop {r4, r6, pc}"
    image, sites, _ = build(tmp_path, {"arithmetic": arithmetic}, raw)
    # Entered at mov r2,r1, R1 is unknown at the call.
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["mode"] == "entries"
    assert scan(image)["narrowing"].startswith("code_address_arithmetic@")
    # Without the word nothing enters there.
    (tmp_path / "plain").mkdir()
    image, sites, _ = build(tmp_path / "plain", {"arithmetic": arithmetic})
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT


@pytest.mark.parametrize("arithmetic, size", [
    # Found in unsized code once the loop has drained its work list.
    ("movw r6,#:lower16:(sink+1)\nmovt r6,#:upper16:(sink+1)\nsubs r6,r6,r0\nstr r6,[r4]", 14),
    # Found while the work list is still being followed.
    ("add r2,pc\nstr r2,[r4]", 6),
])
def test_withdrawal_in_unsized_code_follows_the_restored_words(tmp_path, arithmetic, size):
    """A number deferred under the narrowing names unsized code with an unresolved transfer.

    When unsized code withdraws the narrowing the number is an entry again,
    and the code it names must be followed: its transfer may go anywhere.
    """
    fragment = "bare:\n{a}\nb bare\n.Lnamed:\nldr r3,[r0]\nbx r3\n{word}"
    (tmp_path / "probe").mkdir()
    _, _, symbols = build(tmp_path / "probe", {"to_gap": "b.w bare"}, fragment.format(a=arithmetic, word=""))
    named = symbols["bare"] + size
    word = f".pushsection .rodata\n.balign 4\n.word {named + 1:#x}\n.popsection"
    image, sites, _ = build(tmp_path, {"to_gap": "b.w bare"}, fragment.format(a=arithmetic, word=word))
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["reason"] == f"gap_transfer@{named + 2:#x}"
    # Without the number nothing reaches that transfer.
    (tmp_path / "plain").mkdir()
    image, sites, _ = build(tmp_path / "plain", {"to_gap": "b.w bare"}, fragment.format(a=arithmetic, word=""))
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    assert scan(image)["mode"] == "entries" and scan(image)["narrowing"] != "allowed"


def test_undecodable_stream_inside_an_instruction_enters_the_next_one(tmp_path):
    """A referenced stream that does not decode resumes, with unknown words, at the next halfword.

    The second halfword of ``str.w lr,[r0,#0x800]`` (0xe800) begins a 32-bit
    encoding that does not decode with the ``mov r2,r1`` after it: a fault
    handler may resume at ``mov r2,r1``, after ``movs r1,#7``.
    """
    functions = {"target": "movs r1,#7\nstr.w lr,[r0,#0x800]\nmov r2,r1\nbl sink"}
    image, sites, _ = build(tmp_path, functions, ".pushsection .rodata\n.balign 4\n.word target+5\n.popsection")
    assert facts(image, sites["target"][0], **CONTRACT) == {}
    assert scan(image)["mode"] == "entries"
    (tmp_path / "plain").mkdir()
    image, sites, _ = build(tmp_path / "plain", functions)
    assert facts(image, sites["target"][0], **CONTRACT) == {"r1": 7, "r2": 7}


@pytest.mark.parametrize("load", ["ldr r3,={:#x}", "movw r3,#{:#x}"])
def test_unrelocated_numbers_in_code_are_data_under_the_contract(tmp_path, load):
    """A literal or immediate equal to an instruction start inside a function (a ztest line number) is a number."""
    (tmp_path / "probe").mkdir()
    _, _, symbols = build(tmp_path / "probe", {"numeric": load.format(0) + "\nbx lr"})
    middle = symbols["constant"] + 8
    functions = {"numeric": load.format(middle + 1) + "\nbx lr", "dispatch": CALLBACK}
    image, sites, _ = build(tmp_path, functions)
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    assert scan(image)["mode"] == "entries"
    # Without the contract the number may be a code pointer, and the callback names everything.
    assert facts(image, sites["constant"][0], **LOCAL) == {}


def test_relocated_movw_pair_still_names_code(tmp_path):
    """A symbol plus an offset (mov r2,r1 inside ``constant``) is relocated: it names code with no symbol."""
    functions = {"numeric": "movw r3,#:lower16:(constant+9)\nmovt r3,#:upper16:(constant+9)\nbx r3",
                 "dispatch": CALLBACK}
    image, sites, symbols = build(tmp_path, functions)
    assert not any(address & ~1 == symbols["constant"] + 8 for rows in image.symbols.values()
                   for address, _, _ in rows)
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["mode"] == "entries"


WRITABLE_BESIDE_CODE = """
SECTIONS {
  .text 0x8000 : { *(.text) }
  .wtab : { *(.wtab) }
  .rodata : { *(.rodata) }
}
"""


@pytest.mark.parametrize("anchors, tcb, kernels, read", [
    (ZEPHYR_ANCHORS, "", {"zephyr"}, True),
    # FreeRTOS images and images with no kernel keep the train-1 rule: the
    # segment itself must be R-X, so their receipts do not change.
    (FREERTOS_ANCHORS, FREERTOS_TCB, {"freertos"}, False),
    ({}, "", set(), False),
])
def test_literal_in_a_read_only_section_of_a_writable_code_segment(tmp_path, anchors, tcb, kernels, read):
    """Zephyr links a writable table into its flash segment, which ld then marks RWE."""
    raw = f'.pushsection .wtab,"aw"\n.balign 4\nwritable: .word 1\n{tcb}.popsection'
    image, sites, symbols = build(tmp_path, {"literal": "ldr r1,=0x5a5a0001\nmov r2,r1\nbl sink", **anchors}, raw,
                                  script=WRITABLE_BESIDE_CODE, kernel=NO_KERNEL)
    segment, = [p for p in image.loads if p["p_vaddr"] <= symbols["literal"] < p["p_vaddr"] + p["p_memsz"]]
    assert segment["p_flags"] & 7 == 7
    assert set(verified_matches(image)) == kernels
    expected = {"r1": 0x5a5a0001, "r2": 0x5a5a0001} if read else {}
    assert facts(image, sites["literal"][0], **LOCAL) == expected
    # A word in the writable section stays unread, whatever its mapping symbol says.
    assert read_linked_data(image, symbols["writable"], 4, {symbols["writable"]: {"$d"}},
                            [symbols["writable"]]) is None


# Unsized assembly (a C runtime start-up) calls hooks through registers.
def test_unsized_register_transfer_with_a_literal_destination_is_resolved(tmp_path):
    raw = ".thumb_func\nbare:\nldr r3,=hook\ncmp r3,#0\nbeq 1f\nblx r3\n1: b bare\n.ltorg\n"
    image, sites, _ = build(tmp_path, {"hook": "movs r1,#1", "start": "b.w bare"}, raw)
    # No contract needed: the destination is a proven literal.
    assert facts(image, sites["constant"][0], **LOCAL) == CONSTANT
    assert scan(image)["mode"] == "entries"


# The literal proves the destination only on one straight line with no
# other way in and no predicated definition.
@pytest.mark.parametrize("functions, raw", [
    # Sized code jumps into the line just before the transfer with R3 loaded from memory.
    ({"jumper": "ldr r3,[r0]\nb.w land"}, ".thumb_func\nbare:\nldr r3,=hook\nland: blx r3\nb bare\n.ltorg\n"),
    # The literal load is skipped when the IT condition fails.
    ({}, ".thumb_func\nbare:\nldr r3,[r1]\ncmp r0,#0\nit eq\nldreq r3,=hook\nblx r3\nb bare\n.ltorg\n"),
])
def test_unsized_register_transfer_literal_refusals(tmp_path, functions, raw):
    image, sites, _ = build(tmp_path, {"hook": "movs r1,#1", "start": "b.w bare", **functions}, raw)
    assert facts(image, sites["constant"][0], **LOCAL) == {}
    assert scan(image)["reason"].startswith("gap_transfer@")


@pytest.mark.parametrize("body, narrow", [
    ("ldr r3,[r0]\nbx r3", True),            # a loaded target: bounded by the contract
    ("ldr r3,[r0]\nadds r3,#2\nbx r3", False),  # visible arithmetic: refused
    ("ldr r3,[r0]\ncmp r1,#0\nit eq\naddeq r3,#2\nbx r3", False),  # predicated arithmetic: refused
    # A predicated load: the skipped arm leaves the computed R3. The one-at-a-time
    # decoder sees no IT for ldreq, so only ``predicated`` makes it conditional.
    ("adds r3,r0,#1\ncmp r1,#0\nit eq\nldreq r3,[r2]\nbx r3", False),
])
def test_unsized_register_transfer_under_the_contract(tmp_path, body, narrow):
    image, sites, _ = build(tmp_path, {"dispatch": CALLBACK, "to_gap": "b.w bare"}, f"bare:\n{body}\n")
    if narrow:
        assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
        assert scan(image)["mode"] == "entries"
    else:
        assert facts(image, sites["constant"][0], **CONTRACT) == {}
        assert scan(image)["reason"].startswith("gap_transfer@")
    assert facts(image, sites["constant"][0], **LOCAL) == {}


def test_eh_frame_rel32_is_admitted_without_a_dwarf_unwinder(tmp_path):
    """Call-frame information beside EHABI tables (ChibiOS's start-up) carries REL32 words nobody reads."""
    image, sites, _ = build(tmp_path, {"dispatch": CALLBACK}, cfi=True)
    assert any(section.name == ".eh_frame" for section in image.elf.iter_sections())
    assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    (tmp_path / "unwinder").mkdir()
    image, sites, _ = build(tmp_path / "unwinder", {"dispatch": CALLBACK, "__register_frame_info": "nop"},
                            cfi=True)
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["narrowing"].startswith("relocation_type:3@")
    # A REL32 word outside .eh_frame (a PC-relative offset to code) may be read: refused.
    (tmp_path / "rodata").mkdir()
    image, sites, _ = build(tmp_path / "rodata", {"dispatch": CALLBACK},
                            ".pushsection .rodata\n.balign 4\n.word sink - .\n.popsection")
    assert facts(image, sites["constant"][0], **CONTRACT) == {}
    assert scan(image)["mode"] == "whole_image"
    assert scan(image)["narrowing"].startswith("relocation_type:3@")


def test_number_naming_the_inside_of_an_unsized_instruction_is_no_entry(tmp_path):
    """A MOVW constant equal to the second halfword of unsized code decoded from its $t mark (RTX5's crt0)."""
    raw = "bare:\nmovw r4,#0x487\nbx lr\n"
    (tmp_path / "probe").mkdir()
    _, _, symbols = build(tmp_path / "probe", {"numbers": "movw r0,#0\nbx lr"}, raw)
    inside = symbols["bare"] + 2
    image, sites, _ = build(tmp_path, {"numbers": f"movw r0,#{inside & 0xffff:#x}\nbx lr"}, raw)
    assert symbols["bare"] == min(row[0] for row in image.symbols["bare"])
    assert facts(image, sites["constant"][0], **LOCAL) == CONSTANT
    assert scan(image)["mode"] == "entries"


@pytest.mark.parametrize("use, narrow", [
    ("clz r6,r6\nlsrs r6,r6,#5\nstr r6,[r4]", True),  # gcc's a == b: a zero test
    ("str r6,[r4]", False),                            # the difference itself is kept
    ("mov r1,r6\nmovs r6,#0\nstr r1,[r4]", False),      # copied before it dies
    ("bl sink\nclz r6,r6\nstr r6,[r4]", False),         # kept across a call
    # A conditional branch ends the straight line: the difference may be used after it.
    ("bne 1f\nmovs r6,#1\n1: str r6,[r4]", False),
    ("cmp r6,#0\nbne 1f\nmovs r6,#1\n1: str r6,[r4]", False),
    ("cbz r6,1f\nmovs r6,#1\n1: str r6,[r4]", False),
])
def test_code_address_difference_only_compared_with_zero(tmp_path, use, narrow):
    """RT-Thread compares a handler with rt_signal_install's result as SUBS; CLZ; LSRS #5."""
    body = f"push {{r4, r6, lr}}\nldr r6,=sink+1\nbl sink\nsubs r6,r6,r0\n{use}\npop {{r4, r6, pc}}"
    image, sites, _ = build(tmp_path, {"dispatch": CALLBACK, "compare": body})
    if narrow:
        assert facts(image, sites["constant"][0], **CONTRACT) == CONSTANT
    else:
        assert facts(image, sites["constant"][0], **CONTRACT) == {}
        assert scan(image)["narrowing"].startswith("code_address_arithmetic@")


@pytest.mark.parametrize("body, narrow", [
    # RT-Thread -O2 tail-calls a device hook: the pointer is loaded into LR, copied, LR restored.
    ("push {r4, lr}\nldr.w lr, [r0, #52]\nmov ip, lr\npop {r4, lr}\nbx ip", True),
    # LR from the entry is the active call's return address.
    ("mov ip, lr\nbx ip", True),
    # After a BL, LR is a finished call's return address: jumping there is no referenced target.
    ("push {r4, lr}\nbl sink\nmov ip, lr\npop {r4, lr}\nbx ip", False),
])
def test_register_transfer_through_a_copy_of_lr(tmp_path, body, narrow):
    image, sites, _ = build(tmp_path, {"hook": body})
    assert facts(image, sites["constant"][0], **CONTRACT) == (CONSTANT if narrow else {})
    if not narrow:
        assert scan(image)["mode"] == "whole_image" and scan(image)["reason"].startswith("register_transfer@")


# Catalog train 2's entry-scan rules, each on a fixture where it keeps the
# scan narrow for a direct-services kernel (Zephyr's anchors here). FreeRTOS
# images and images with no kernel keep catalog train 1's scan, which falls
# back to the whole image or enters the call's middle on each: their receipts
# do not change.
COMPARE = "push {r4, r6, lr}\nldr r6,=sink+1\nbl sink\nsubs r6,r6,r0\nclz r6,r6\nlsrs r6,r6,#5\nstr r6,[r4]\npop {r4, r6, pc}"
TRAIN2_ENTRY_RULES = {
    "lr_copy": ({"hook": "mov ip, lr\nbx ip"}, "", False),
    "loaded_lr": ({"hook": "push {r4, lr}\nldr.w lr, [r0, #52]\nmov ip, lr\npop {r4, lr}\nbx ip"}, "", False),
    "zero_compare": ({"dispatch": CALLBACK, "compare": COMPARE}, "", False),
    "eh_frame_rel32": ({"dispatch": CALLBACK}, "", True),
    "unsized_transfer": ({"dispatch": CALLBACK, "to_gap": "b.w bare"}, "bare:\nldr r3,[r0]\nbx r3\n", False),
    # A literal equal to mov r2,r1 inside ``constant`` (at 0x8008): a number.
    "unrelocated_literal": ({"numeric": "ldr r3,=0x8009\nbx lr", "dispatch": CALLBACK}, "", False),
    "unrelocated_movw": ({"numeric": "movw r3,#0x8009\nbx lr", "dispatch": CALLBACK}, "", False),
}


@pytest.mark.parametrize("kernel, refined", [(ZEPHYR, True), (FREERTOS, False), (NO_KERNEL, False)],
                         ids=["zephyr", "freertos", "no_kernel"])
@pytest.mark.parametrize("rule", sorted(TRAIN2_ENTRY_RULES))
def test_train2_entry_rules_apply_to_the_direct_services_kernels_only(tmp_path, rule, kernel, refined):
    functions, raw, cfi = TRAIN2_ENTRY_RULES[rule]
    image, sites, symbols = build(tmp_path, functions, raw, cfi=cfi, kernel=kernel)
    assert symbols["constant"] == 0x8000
    assert ("zephyr" in verified_matches(image)) == refined
    assert facts(image, sites["constant"][0], **CONTRACT) == (CONSTANT if refined else {})
    if refined:
        assert scan(image)["mode"] == "entries"
