"""Constant call words that GCC keeps where the intraprocedural scan used to lose them.

Each fixture links a call whose words the WAIT classification needs (a
timeout) after an instruction or call that once cleared every fact, and a
variant where the fact really is unknown.
"""
import shutil
import subprocess

import pytest

from firminspector.linked.catalog import PROFILES
from firminspector.linked.image import LinkedImage
from firminspector.linked.workload.arguments import parameter_layouts
from firminspector.linked.workload.inference import function_symbol

from firminspector.linked.freertos import caller_facts
from firminspector.linked.providers import verified_matches

from test_entry_scan import FREERTOS, LOCAL, NO_KERNEL, ZEPHYR, build, facts


def words(tmp_path, body, functions=None, raw="", kernel=ZEPHYR):
    image, sites, _ = build(tmp_path, {"caller": body, **(functions or {})}, raw, kernel=kernel)
    return facts(image, sites["caller"][-1], **LOCAL)


@pytest.mark.parametrize("store, expected", [
    # GCC stores a stacked 8-byte argument (Zephyr's k_timeout_t) with STRD.
    ("strd r2, r3, [sp]", {"[sp+0]": 0, "[sp+4]": 0xffffffff}),
    ("strd r2, r3, [sp, #8]", {"[sp+8]": 0, "[sp+12]": 0xffffffff}),
    # Writeback moves SP; another base may alias any slot.
    ("strd r2, r3, [sp, #-8]!", {}),
    ("strd r2, r3, [r1]", {}),
])
def test_stacked_doubleword_argument(tmp_path, store, expected):
    body = f"push {{r4, lr}}\nsub sp, #16\nmovs r2, #0\nmov.w r3, #-1\n{store}\nbl sink\nadd sp, #16\npop {{r4, pc}}"
    found = words(tmp_path, body)
    assert {key: value for key, value in found.items() if key.startswith("[sp")} == expected


def test_ldrd_reload_of_tracked_slots(tmp_path):
    body = ("push {r4, lr}\nsub sp, #16\nmovs r2, #7\nmovs r3, #9\nstrd r2, r3, [sp, #8]\nmovs r2, #0\n"
            "movs r3, #0\nldrd r0, r1, [sp, #8]\nbl sink\nadd sp, #16\npop {r4, pc}")
    assert {key: words(tmp_path, body)[key] for key in ("r0", "r1")} == {"r0": 7, "r1": 9}


@pytest.mark.parametrize("r9_use, kept", [(None, True), (0, True), (1, False)])
def test_r9_survives_a_call_when_the_attributes_make_it_callee_saved(tmp_path, r9_use, kept):
    raw = "" if r9_use is None else f".eabi_attribute 14, {r9_use}"
    body = "push {r9, lr}\nmov.w r9, #-1\nbl sink\nmov r3, r9\nbl sink\npop {r9, pc}"
    image, sites, _ = build(tmp_path, {"caller": body}, raw)
    found = facts(image, sites["caller"][-1], immutable_literals=True, aapcs_calls=True)
    assert (found.get("r3") == 0xffffffff) == kept


# GCC -fipa-ra: a static helper that never writes R2 leaves it live across the call.
CHECK = "push {r4, lr}\nldr r4, =0x20000000\nadds r3, r0, r1\nstr r3, [r4]\npop {r4, pc}"


# A function whose symbol covers its first instruction only.
CUT = (".global cut\n.thumb_func\n.type cut,%function\ncut:\nmovs r3, #1\n.size cut, 2\nmovs r2, #1\nbx lr")


@pytest.mark.parametrize("helper, kept", [
    (CHECK, True),
    ("push {r4, lr}\nbl leaf\npop {r4, pc}", True),     # through a callee that writes only R3
    ("b.w leaf", True),                                 # a tail branch to it
    ("movs r2, #1\nbx lr", False),                      # writes R2
    ("push {r4, lr}\nbl writes_r2\npop {r4, pc}", False),
    ("svc #0\nbx lr", False),                           # a handler may change the stacked R2
    ("bkpt 0xab\nbx lr", False),                        # semihosting: the debugger writes the result
    ("udf #1\nbx lr", False),                           # a handler may emulate it
    ("cmp r0, #0\nit eq\nbxeq lr\nmovs r2, #1", False),  # the skipped return reaches the write
    ("push {r4, lr}\nbl cut\npop {r4, pc}", False),    # its callee falls past its symbol's end
    ("bx lr\n$a.x:\nnop\nnop", False),                  # part of its range is not Thumb code
    ("push {r4, lr}\nblx r3\npop {r4, pc}", False),     # an indirect call
    ("push {r4, lr}\ncbz r0, 1f\nbl helper\n1: pop {r4, pc}", False),  # recursion
    ("cbz r0, 1f\nbx lr\n1: b.w writes_r2", False),     # a conditional path to a writer
    # Capstone 5 reports no write for these; every register operand counts.
    ("stmdb r2!, {r4, r5}", False),                     # the decremented base
    ("stmia r2!, {r4, r5}", False),
    ("mrc p7, 0, r2, c0, c0, 0", False),                # a coprocessor read
    ("mrrc p7, 0, r1, r2, c0", False),
    ("mcr p7, 0, r1, c0, c0, 0", True),                 # reads R1 only, but counts as writing it
])
def test_call_preserves_registers_its_callee_never_writes(tmp_path, helper, kept):
    functions = {"helper": helper, "leaf": "movs r3, #1", "writes_r2": "movs r2, #1"}
    body = "push {r4, lr}\nmovs r2, #0\nbl helper\nmov r1, r2\nbl sink\npop {r4, pc}"
    image, sites, _ = build(tmp_path, {"caller": body, **functions}, CUT)
    found = facts(image, sites["caller"][-1], immutable_literals=True, aapcs_calls=True)
    assert (found.get("r1") == 0) == kept
    # Without aapcs_calls no call returns a known register.
    assert "r1" not in facts(image, sites["caller"][-1], immutable_literals=True)


@pytest.mark.parametrize("helper, kept", [
    # The -O0 frame: R7 = SP after the locals, restored with mov sp, r7.
    ("push {r7, lr}\nsub sp, #8\nadd r7, sp, #0\nstr r0, [r7, #4]\nadds r7, #8\nmov sp, r7\npop {r7, pc}", True),
    # A local's address, below the saved registers, may go to a call or memory.
    ("push {r4, lr}\nsub sp, #8\nmov r0, sp\nbl leaf\nadd sp, #8\npop {r4, pc}", True),
    ("push {r4, lr}\nsub sp, #8\nadd r3, sp, #4\nldr r1, =0x20000000\nstr r3, [r1]\nadd sp, #8\npop {r4, pc}", True),
    ("str lr, [sp, #-4]!\nldr pc, [sp], #4", True),
    ("push {r4, lr}\npop {r4, lr}\nb.w leaf", True),
    # newlib's setjmp: it stores SP and LR, and returns again from longjmp.
    ("mov ip, sp\nstmia r0!, {r4-r11, ip, lr}\nmovs r0, #0", False),
    ("str lr, [r0]", False),
    ("mov r3, lr\nldr r1, =0x20000000\nstr r3, [r1]", False),
    ("push {lr}\npop {r3}\nldr r1, =0x20000000\nstr r3, [r1]", False),
    ("mov r0, lr\npush {r4, lr}\nbl leaf\npop {r4, pc}", False),     # passes its return address
    # A context switch: the call resumes on another thread's registers.
    ("push {r4-r11, lr}\nstr sp, [r1]\nldr sp, [r0]\npop {r4-r11, pc}", False),
    ("push {r4-r11, lr}\nstr sp, [r1]\npop {r4-r11, pc}", False),   # saves only; another routine resumes
    ("ldr sp, [r0]\npop {r4-r11, pc}", False),                       # resumes only
    ("push {r4, lr}\nmov r3, sp\nldr r1, =0x20000000\nstr r3, [r1]\npop {r4, pc}", False),
    ("push {r4, lr}\nadd r0, sp, #4\nbl leaf\npop {r4, pc}", False),  # the saved LR's address to a call
    # Capstone 5 omits USAT's source: it still derives R0 from the saved LR's address.
    ("push {r4, lr}\nadd r3, sp, #4\nusat r0, #31, r3\nmovs r3, #0\nbl leaf\npop {r4, pc}", False),
    ("mov r0, sp", False),                                           # returns its caller's SP
    ("msr PSP, r0", False),
    ("msr MSP, r0", False),
    ("mrs r3, PSP\nldr r1, =0x20000000\nstr r3, [r1]", False),
    ("push {r4, lr}\nsub sp, sp, r0\nmov sp, r4\npop {r4, pc}", False),  # SP from an unknown register
    ("push {lr}\nsub sp, #4\npop {pc}", False),                      # returns through a slot not holding LR
    ("push {r4, lr}\nmov lr, r0\npop {r4}\nadd sp, #4\nbx lr", False),  # returns to another address
    ("push {r4, lr}\nadd sp, #8\nb.w leaf", True),
    ("push {r4, lr}\nmovs r3, #0\nmov lr, r3\nadd sp, #8\nb.w leaf", False),  # tail branch with another LR
])
def test_call_that_may_return_twice_or_on_another_frame(tmp_path, helper, kept):
    """A word in R0-R3/R12 survives a call only if the call returns once, through its own frame."""
    functions = {"helper": helper, "leaf": "movs r3, #1"}
    body = "push {r4, lr}\nmovs r2, #0\nbl helper\nmov r1, r2\nbl sink\npop {r4, pc}"
    image, sites, _ = build(tmp_path, {"caller": body, **functions})
    found = facts(image, sites["caller"][-1], immutable_literals=True, aapcs_calls=True)
    assert (found.get("r1") == 0) == kept


# Semihosting (Zephyr's semihost_exec): the call returns the debugger's
# result in R0, not the operation number it passed.
@pytest.mark.parametrize("trap", ["bkpt 0xab", "udf #0", "svc #0"])
def test_trap_result_is_not_the_argument(tmp_path, trap):
    functions = {"semihost": f"{trap}"}
    body = "push {r4, lr}\nmovs r0, #1\nbl semihost\nmovs r1, #0\nbl sink\npop {r4, pc}"
    image, sites, _ = build(tmp_path, {"caller": body, **functions})
    assert facts(image, sites["caller"][-1], **LOCAL) == {"r1": 0}


@pytest.mark.parametrize("between, kept", [
    ("clz r0, r0", True),            # register-only arithmetic writes its destination alone
    ("rbit r0, r0", True),
    ("msr BASEPRI, r0", True),       # an interrupt mask changes no register or memory
    ("msr PRIMASK, r0", True),
    ("cpsid i", True),
    ("dsb", True),
    ("msr PSP, r0", False),          # may move the stack
    ("msr CONTROL, r0", False),
    ("clz r5, r0", False),
])
def test_instructions_that_keep_other_facts(tmp_path, between, kept):
    body = f"push {{r4, r5, lr}}\nmovs r5, #0\n{between}\nmov r1, r5\nbl sink\npop {{r4, r5, pc}}"
    assert (words(tmp_path, body).get("r1") == 0) == kept


ABSTRACT = r"""
typedef struct { long long ticks; } k_timeout_t;
struct k_heap { int unused; };
extern volatile int sink_word;

void *k_heap_alloc(struct k_heap *heap, unsigned bytes, k_timeout_t timeout)
{
    sink_word = (int)timeout.ticks + (int)bytes;
    return heap;
}

void *caller(struct k_heap *heap)
{
    return k_heap_alloc(heap, 4, (k_timeout_t){0});
}
"""


def test_out_of_line_copy_of_an_inlined_function_has_a_layout(tmp_path):
    """GCC -O2 puts the name and parameter types on the abstract origin of the DIE with the address."""
    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires GNU Arm embedded tools")
    (tmp_path / "heap.c").write_text(ABSTRACT)
    (tmp_path / "start.s").write_text(".syntax unified\n.thumb\n.global _start\n.thumb_func\n_start: b .\n"
                                      ".data\n.global sink_word\nsink_word: .word 0\n")
    elf = tmp_path / "heap.elf"
    subprocess.run([cc, "-mcpu=cortex-m4", "-mthumb", "-O2", "-g", "-nostdlib", "-Wl,-e,_start",
                    "heap.c", "start.s", "-o", elf], cwd=tmp_path, check=True)
    info = subprocess.run(["arm-none-eabi-readelf", "--debug-dump=info", elf], capture_output=True,
                          text=True).stdout
    assert "DW_AT_abstract_origin" in info
    image = LinkedImage(elf)
    profile = next(p for p in PROFILES if p.name == "zephyr")
    symbols = {name: symbol for name in image.symbols if (symbol := function_symbol(image, name))}
    assert parameter_layouts(image, profile, symbols)["k_heap_alloc"][2] == (2, 8)


def test_writeback_base_is_not_kept_across_the_call(tmp_path):
    """The review's case: ``stmdb r0!`` returns R0 - 8, not the pointer the caller passed."""
    body = "push {r4, lr}\nldr r0, =0x20000010\nbl helper\nmov r1, r0\nbl sink\npop {r4, pc}"
    for name, helper in (("stmdb", "stmdb r0!, {r4, r5}"), ("mrc", "mrc p7, 0, r0, c0, c0, 0")):
        (tmp_path / name).mkdir()
        assert words(tmp_path / name, body, {"helper": helper}) == {}


# Catalog train 2's call-word rules, each on a fixture where it keeps a word
# for a direct-services kernel. FreeRTOS images and images with no kernel keep
# catalog train 1's words (``literals.direct_services_kernel``).
TRAIN2_WORD_RULES = {
    "strd": ("push {r4, lr}\nsub sp, #16\nmovs r2, #0\nmov.w r3, #-1\nstrd r2, r3, [sp]\nbl sink\n"
             "add sp, #16\npop {r4, pc}", {}, "[sp+4]", 0xffffffff),
    "ldrd": ("push {r4, lr}\nsub sp, #16\nmovs r2, #7\nmovs r3, #9\nstr r2, [sp, #8]\nstr r3, [sp, #12]\n"
             "movs r2, #0\nmovs r3, #0\nldrd r0, r1, [sp, #8]\nbl sink\nadd sp, #16\npop {r4, pc}", {}, "r1", 9),
    "call_clobbers": ("push {r4, lr}\nmovs r2, #0\nbl helper\nmov r1, r2\nbl sink\npop {r4, pc}",
                      {"helper": CHECK}, "r1", 0),
    "r9_attributes": ("push {r9, lr}\nmov.w r9, #-1\nbl sink\nmov r3, r9\nbl sink\npop {r9, pc}", {}, "r3",
                      0xffffffff),
    "interrupt_mask": ("push {r4, r5, lr}\nmovs r5, #0\nmsr BASEPRI, r0\nmov r1, r5\nbl sink\npop {r4, r5, pc}",
                       {}, "r1", 0),
    "register_only": ("push {r4, r5, lr}\nmovs r5, #0\nclz r0, r0\nmov r1, r5\nbl sink\npop {r4, r5, pc}",
                      {}, "r1", 0),
}


@pytest.mark.parametrize("kernel, refined", [(ZEPHYR, True), (FREERTOS, False), (NO_KERNEL, False)],
                         ids=["zephyr", "freertos", "no_kernel"])
@pytest.mark.parametrize("rule", sorted(TRAIN2_WORD_RULES))
def test_train2_call_word_rules_apply_to_the_direct_services_kernels_only(tmp_path, rule, kernel, refined):
    body, functions, key, value = TRAIN2_WORD_RULES[rule]
    image, sites, _ = build(tmp_path, {"caller": body, **functions}, kernel=kernel)
    assert ("zephyr" in verified_matches(image)) == refined
    found = facts(image, sites["caller"][-1], **LOCAL)
    assert (found.get(key) == value) == refined


def test_redirecting_a_call_a_kept_scratch_word_depends_on_rescans(tmp_path, monkeypatch):
    """A scratch word kept across ``bl helper`` depends on helper's body and on what helper calls.

    A consumer may redirect either call to a specialized copy that writes the
    register. Neither transfer is offered to ``preserves_call_arguments``, so
    either edit invalidates the cached words. A call to a callee that may
    write every scratch register kept nothing and still is.
    """
    functions = {"helper": "push {r4, lr}\nbl leaf\npop {r4, pc}", "leaf": "movs r3, #1",
                 "writer": "movs r0, #0\nmovs r1, #0\nmovs r2, #0\nmovs r3, #0\nmov ip, r0"}
    body = ("push {r4, lr}\nmovs r2, #0\nbl helper\nmov r1, r2\nbl sink\n"
            "movs r2, #5\nbl writer\nmovs r1, #0\nbl sink\npop {r4, pc}")
    image, sites, _ = build(tmp_path, {"caller": body, **functions})
    to_helper, after_helper, to_writer, last = sites["caller"]
    inner, = sites["helper"]
    assert facts(image, after_helper, **LOCAL)["r1"] == 0
    shapes = image._service_caller_facts[2]
    assert to_helper not in shapes and inner not in shapes
    assert to_writer in shapes

    scans = []
    original = caller_facts._scan
    monkeypatch.setattr(caller_facts, "_scan", lambda *a, **k: scans.append(1) or original(*a, **k))
    image.preserves_call_arguments = lambda span, cached: span[0] in cached
    for site, rescans in ((to_writer, 0), (to_helper, 1), (inner, 1)):
        scans.clear()
        image.edits = [(site, site + 4)]
        image._service_caller_facts = (0, *image._service_caller_facts[1:])
        caller_facts.call_arguments(image, last, **LOCAL)
        assert len(scans) == rescans, hex(site)
