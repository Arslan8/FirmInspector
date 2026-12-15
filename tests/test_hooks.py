"""A service call that may run a registered application hook has an incomplete effect."""
import pytest

from firminspector.linked.catalog import PROFILES
from firminspector.linked.workload.inference import infer

from test_entry_scan import build

CONTRACT = {"immutable_literals": True, "aapcs_calls": True, "referenced_indirect_targets": True}
LOCAL = {"immutable_literals": True, "aapcs_calls": True}


def rows(image, kernel, options):
    profile = next(p for p in PROFILES if p.name == kernel)
    image._service_caller_facts = None
    return {row["service"]: row for row in infer(image, profile, options).report()["services"]}


THREADX = {
    "_tx_semaphore_put": "ldr r1, [r0, #20]\ncbz r1, 1f\npush {r4, lr}\nblx r1\npop {r4, lr}\n1: movs r0, #0",
    "_txe_semaphore_put": "b.w _tx_semaphore_put",
    "_tx_semaphore_get": "movs r0, #0",
    "app": "push {r4, lr}\nldr r0, =0x20000000\nbl _txe_semaphore_put\nldr r0, =0x20000000\nmovs r1, #0\n"
           "bl _tx_semaphore_get\npop {r4, pc}",
}
SETTER = {"_tx_semaphore_put_notify": "str r1, [r0, #20]\nmovs r0, #0"}


@pytest.mark.parametrize("registration, options, incomplete", [
    ({}, CONTRACT, False),                                              # no setter linked
    ({"setup": "push {r4, lr}\nldr r1, =app+1\nbl _tx_semaphore_put_notify\npop {r4, pc}"}, CONTRACT, True),
    ({"setup": "push {r4, lr}\nmovs r1, #0\nbl _tx_semaphore_put_notify\npop {r4, pc}"}, CONTRACT, False),
    ({"setup": "push {r4, lr}\nmovs r1, #0\nbl _tx_semaphore_put_notify\npop {r4, pc}"}, LOCAL, True),
    ({"setup": "bx lr"}, CONTRACT, False),                              # linked, never called
    ({"setup": "bx lr"}, LOCAL, True),                                  # may be called through a computed address
    ({"setup": "push {r4, lr}\nmov r1, r2\nbl _tx_semaphore_put_notify\npop {r4, pc}"}, CONTRACT, True),
])
def test_threadx_notify_callback(tmp_path, registration, options, incomplete):
    functions = {**THREADX, **(SETTER if registration else {}), **registration}
    image, _, _ = build(tmp_path, functions)
    found = rows(image, "threadx", options)
    put, get = found["_txe_semaphore_put"], found["_tx_semaphore_get"]
    assert (put.get("effect") == "incomplete") == incomplete
    if incomplete:
        assert put["hooks"] == ["_tx_semaphore_put_notify"]
    assert "effect" not in get   # no notify callback on the get path


RTTHREAD = {
    # GCC -O2 reaches the static hook word through a section anchor.
    "rt_sem_take": "ldr r3, =hooks\nldr r3, [r3, #4]\ncbz r3, 1f\npush {r4, lr}\nblx r3\npop {r4, lr}\n1: movs r0, #0",
    "rt_mutex_take": "movs r0, #0",
    "rt_object_take_sethook": "ldr r3, =hooks+4\nstr r0, [r3]",
    "app": "push {r4, lr}\nldr r0, =0x20000000\nmovs r1, #0\nbl rt_sem_take\nmovs r1, #0\nbl rt_mutex_take\n"
           "pop {r4, pc}",
}
HOOK_WORDS = """
.section {section},"aw"{kind}
.balign 4
hooks: .word 0
.type rt_object_take_hook,%object
.size rt_object_take_hook,4
rt_object_take_hook: .word {initial}
"""


@pytest.mark.parametrize("setup, initial, incomplete", [
    ("bx lr", None, False),                                                  # setter never called, word zero
    ("push {r4, lr}\nldr r0, =app+1\nbl rt_object_take_sethook\npop {r4, pc}", None, True),
    ("push {r4, lr}\nmovs r0, #0\nbl rt_object_take_sethook\npop {r4, pc}", None, False),
    ("bx lr", "app+1", True),                                                # a non-null initial hook
])
def test_rtthread_object_hook_word(tmp_path, setup, initial, incomplete):
    data = (HOOK_WORDS.format(section=".bss", kind=",%nobits", initial=0) if initial is None
            else HOOK_WORDS.format(section=".data", kind="", initial=initial))
    image, _, _ = build(tmp_path, {**RTTHREAD, "setup": setup}, data)
    found = rows(image, "rtthread", CONTRACT)
    assert (found["rt_sem_take"].get("effect") == "incomplete") == incomplete
    if incomplete:
        assert found["rt_sem_take"]["hooks"] == ["rt_object_take_hook"]
    assert "effect" not in found["rt_mutex_take"]


@pytest.mark.parametrize("callback, incomplete", [("movs r3, #0", False), ("ldr r3, =app+1", True)])
def test_rtthread_data_queue_notify(tmp_path, callback, incomplete):
    functions = {
        "rt_data_queue_init": "str r3, [r0, #8]\nmovs r0, #0",
        "rt_data_queue_push": "ldr r3, [r0, #8]\ncbz r3, 1f\npush {r4, lr}\nblx r3\npop {r4, lr}\n1: movs r0, #0",
        "app": f"push {{r4, lr}}\nldr r0, =0x20000000\nmovs r1, #4\nmovs r2, #1\n{callback}\n"
               "bl rt_data_queue_init\nldr r0, =0x20000000\nmovs r3, #0\nbl rt_data_queue_push\npop {r4, pc}",
    }
    image, _, _ = build(tmp_path, functions)
    found = rows(image, "rtthread", CONTRACT)
    assert (found["rt_data_queue_push"].get("effect") == "incomplete") == incomplete


def report(image, kernel, options):
    profile = next(p for p in PROFILES if p.name == kernel)
    image._service_caller_facts = None
    return infer(image, profile, options).report()


# A task (registered through _tx_thread_create) whose walk passes through a
# call that may run a registered notify callback has no complete call walk.
@pytest.mark.parametrize("registered", [False, True])
def test_task_walk_through_a_hooked_call_is_incomplete(tmp_path, registered):
    callback = "ldr r1, =worker+1" if registered else "movs r1, #0"
    functions = {**THREADX, **SETTER,
                 "_tx_thread_create": "movs r0, #0",
                 "worker": "push {r4, lr}\nldr r0, =0x20000000\nbl _txe_semaphore_put\npop {r4, pc}",
                 "setup": f"push {{r4, lr}}\nldr r0, =0x20000000\n{callback}\nbl _tx_semaphore_put_notify\n"
                          "ldr r0, =0x20000100\nmovs r1, #0\nldr r2, =worker+1\nbl _tx_thread_create\npop {r4, pc}"}
    image, _, _ = build(tmp_path, functions)
    found = report(image, "threadx", CONTRACT)
    task, = found["tasks"]
    assert task["entry"] == "worker"
    assert task["complete_call_walk"] is (not registered)
    put, = [row for row in found["services"] if row["caller"] == "worker"]
    assert (put.get("effect") == "incomplete") is registered


# A call through a forwarding helper inherits the hooks of the call it forwards to.
FORWARDER = """
.global fwd
.thumb_func
.type fwd,%function
fwd:
movs r1, #0
b.w _tx_semaphore_put
.size fwd,.-fwd
"""


def test_forwarded_row_inherits_the_hooks(tmp_path):
    functions = {**THREADX, **SETTER,
                 "app": "push {r4, lr}\nldr r0, =0x20000000\nbl fwd\npop {r4, pc}",
                 "setup": "push {r4, lr}\nldr r1, =app+1\nbl _tx_semaphore_put_notify\npop {r4, pc}"}
    image, _, _ = build(tmp_path, functions, FORWARDER)
    rows_ = [row for row in report(image, "threadx", CONTRACT)["services"] if row["service"] == "_tx_semaphore_put"]
    forwarded = [row for row in rows_ if "service_site" in row]
    assert forwarded and all(row["caller"] == "app" for row in forwarded)
    assert all(row.get("effect") == "incomplete" and row["hooks"] == ["_tx_semaphore_put_notify"] for row in rows_)


# Under the contract a setter that is never called directly still registers
# when a word in the image names it, or when a tail branch reaches it.
@pytest.mark.parametrize("extra, raw", [
    ({}, ".pushsection .rodata\n.balign 4\n.word _tx_semaphore_put_notify+1\n.popsection"),
    ({"_txe_semaphore_put_notify": "b.w _tx_semaphore_put_notify",
      "setup": "push {r4, lr}\nmov r1, r2\nbl _txe_semaphore_put_notify\npop {r4, pc}"}, ""),
])
def test_setter_reached_other_than_by_a_direct_call(tmp_path, extra, raw):
    image, _, _ = build(tmp_path, {**THREADX, **SETTER, **extra}, raw)
    assert rows(image, "threadx", CONTRACT)["_txe_semaphore_put"].get("effect") == "incomplete"


# Zephyr: z_impl_k_timer_stop calls the timer's stop_fn (timer.c:209-210),
# set by k_timer_init's third argument or by K_TIMER_DEFINE.
ZEPHYR = {
    "k_timer_init": "str r2, [r0, #8]",
    "z_impl_k_timer_stop": "ldr r3, [r0, #8]\ncbz r3, 1f\npush {r4, lr}\nblx r3\npop {r4, lr}\n1: movs r0, #0",
    "z_impl_k_timer_status_get": "movs r0, #0",
}
STATIC_TIMERS = """
.section .data
.balign 4
.global _k_timer_list_start
_k_timer_list_start:
.type tmr,%object
.size tmr,12
tmr: .word 0, 0, {stop}
.global _k_timer_list_end
_k_timer_list_end:
"""


@pytest.mark.parametrize("stop, raw, incomplete", [
    ("movs r2, #0", "", False),
    ("ldr r2, =app+1", "", True),
    ("movs r2, #0", STATIC_TIMERS.format(stop=0), True),           # no DWARF layout: any static timer
])
def test_zephyr_timer_stop_function(tmp_path, stop, raw, incomplete):
    functions = {**ZEPHYR,
                 "app": f"push {{r4, lr}}\nldr r0, =0x20000000\nmovs r1, #0\n{stop}\nbl k_timer_init\n"
                        "ldr r0, =0x20000000\nbl z_impl_k_timer_stop\nldr r0, =0x20000000\n"
                        "bl z_impl_k_timer_status_get\npop {r4, pc}"}
    image, _, _ = build(tmp_path, functions, raw)
    found = rows(image, "zephyr", CONTRACT)
    assert (found["z_impl_k_timer_stop"].get("effect") == "incomplete") == incomplete
    if incomplete:
        assert found["z_impl_k_timer_stop"]["hooks"] == ["k_timer_init"]
    assert "effect" not in found["z_impl_k_timer_status_get"]
    # Without the contract a linked k_timer_init may be called through a computed address.
    assert rows(image, "zephyr", LOCAL)["z_impl_k_timer_stop"].get("effect") == "incomplete"


STATIC_TIMER_C = r"""
struct k_timer { int timeout[6]; void *wait_q[2]; void (*expiry_fn)(struct k_timer *);
                 void (*stop_fn)(struct k_timer *); };
static void expired(struct k_timer *t) { (void)t; }
__attribute__((used)) static void stopped(struct k_timer *t) { (void)t; }
__attribute__((section("._k_timer.static.tmr"), used)) struct k_timer tmr = { .expiry_fn = expired, .stop_fn = STOP };
void k_timer_init(struct k_timer *t, void (*e)(struct k_timer *), void (*s)(struct k_timer *))
{ t->expiry_fn = e; t->stop_fn = s; }
void z_impl_k_timer_stop(struct k_timer *t) { if (t->stop_fn) t->stop_fn(t); }
void app(void) { z_impl_k_timer_stop(&tmr); }
void _start(void) { app(); for (;;) ; }
"""
STATIC_TIMER_LD = """
SECTIONS {
  .text 0x8000 : { *(.text*) }
  .data 0x20000000 : { _k_timer_list_start = .; KEEP(*(SORT_BY_NAME(._k_timer.static.*))); _k_timer_list_end = .;
                       *(.data*) }
  .bss : { *(.bss*) }
}
"""


# A timer area that starts with bytes no object symbol names (here a timer
# defined in assembly, whose stop_fn is set) is not checked member by member.
UNNAMED_TIMER = ('__asm__(".pushsection ._k_timer.static.aaa,\\"aw\\"\\n.balign 4\\n.space 36\\n.word stopped\\n'
                 '.popsection");\n')


@pytest.mark.parametrize("stop, prefix, incomplete", [("0", "", False), ("stopped", "", True),
                                                      ("0", UNNAMED_TIMER, True)])
def test_zephyr_static_timer_with_a_dwarf_layout(tmp_path, stop, prefix, incomplete):
    import shutil
    import subprocess

    from firminspector.linked.image import LinkedImage

    cc = shutil.which("arm-none-eabi-gcc")
    if not cc:
        pytest.skip("requires GNU Arm embedded tools")
    (tmp_path / "t.c").write_text(STATIC_TIMER_C.replace("STOP", stop) + prefix)
    (tmp_path / "t.ld").write_text(STATIC_TIMER_LD)
    elf = tmp_path / "t.elf"
    subprocess.run([cc, "-mcpu=cortex-m4", "-mthumb", "-O0", "-g", "-nostdlib", "-Wl,--emit-relocs",
                    "-Wl,-T,t.ld", "-Wl,-e,_start", "t.c", "-o", elf], cwd=tmp_path, check=True)
    image = LinkedImage(elf)
    row = rows(image, "zephyr", CONTRACT)["z_impl_k_timer_stop"]
    assert (row.get("effect") == "incomplete") == incomplete


# RT-Thread: Clang materializes the hook word's address with MOVW/MOVT, and
# under LTO the setters are inlined, so a store to the word registers it.
MOVW_TAKE = ("movw r3, #:lower16:rt_object_take_hook\nmovt r3, #:upper16:rt_object_take_hook\n"
             "ldr r3, [r3]\ncbz r3, 1f\npush {r4, lr}\nblx r3\npop {r4, lr}\n1: movs r0, #0")
INLINED_SET = "movw r3, #:lower16:rt_object_take_hook\nmovt r3, #:upper16:rt_object_take_hook\n{value}\nstr r0, [r3]"


@pytest.mark.parametrize("take, setter, setup, incomplete", [
    (MOVW_TAKE, True, "push {r4, lr}\nldr r0, =app+1\nbl rt_object_take_sethook\npop {r4, pc}", True),
    (MOVW_TAKE, True, "bx lr", False),
    # No setter symbol: the application's inlined copy stores the hook.
    (MOVW_TAKE, False, INLINED_SET.format(value="ldr r0, =app+1"), True),
    (MOVW_TAKE, False, INLINED_SET.format(value="movs r0, #0"), False),        # it stores null
    # Through a section anchor plus an ADD, and a store at offset 0.
    (MOVW_TAKE, False, "ldr r3, =hooks\nadds r3, #4\nldr r0, =app+1\nstr r0, [r3]", True),
    # A setter with another name (rt_assert_set_hook) is a store too.
    (RTTHREAD["rt_sem_take"], False, "ldr r3, =hooks\nldr r0, =app+1\nstr r0, [r3, #4]", True),
    # A pointer moved by an immediate writeback (pre- or post-index, LDM/STM)
    # is followed: GCC walks a section anchor that way.
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nstr r1, [r3], #4\nldr r0, =app+1\nstr r0, [r3]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nstr r1, [r3, #4]!\nldr r0, =app+1\nstr r0, [r3]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nstr r1, [r3, #8]!\nldr r0, =app+1\nstr r0, [r3]", False),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nstr r1, [r3, #2]!\nldr r0, =app+1\nstr r0, [r3, #2]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nldr r2, [r3], #4\nldr r0, =app+1\nstr r0, [r3]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nldmia r3!, {r1}\nldr r0, =app+1\nstr r0, [r3]", True),
    # STRD and STM write every word they name.
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nldr r2, =app+1\nstrd r1, r2, [r3]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r2, #0\nldr r1, =app+1\nstrd r1, r2, [r3]", False),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r1, #0\nldr r2, =app+1\nstmia r3!, {r1, r2}", True),
    (MOVW_TAKE, False, "ldr r3, =hooks+8\nmovs r1, #0\nldr r2, =app+1\nstmdb r3, {r1, r2}", True),
    (MOVW_TAKE, False, "ldr r3, =hooks+8\nmovs r2, #0\nldr r1, =app+1\nstmdb r3, {r1, r2}", False),
    # A known register index, and a byte of the word.
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r2, #4\nldr r0, =app+1\nstr r0, [r3, r2]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks\nmovs r0, #1\nstrb r0, [r3, #5]", True),
    # A loop that moves the pointer by a constant reaches the next word: more
    # calls incomplete than needed, never fewer.
    (MOVW_TAKE, False, "ldr r3, =hooks\nldr r0, =app+1\n1: str r0, [r3], #4\nsubs r1, #1\nbne 1b", True),
    # An unknown index stays inside the object the pointer came from.
    (MOVW_TAKE, False, "ldr r3, =hooks\nldr r0, =app+1\nstr r0, [r3, r1]", False),
    # A call kills R0-R3 and R12: the base is unknown after it.
    (MOVW_TAKE, False, "push {r4, lr}\nldr r3, =hooks+4\nbl app\nldr r0, =app+1\nstr r0, [r3]\npop {r4, pc}", False),
    # A predicated move may or may not happen: both values count.
    (MOVW_TAKE, False, "ldr r3, =hooks\ncmp r1, #0\nit eq\naddeq r3, #4\nldr r0, =app+1\nstr r0, [r3]", True),
    (MOVW_TAKE, False, "ldr r3, =hooks+4\ncmp r1, #0\nit eq\naddeq r3, #4\nldr r0, =app+1\nstr r0, [r3]", True),
    # A callee-saved base survives a call (the call returns to the next instruction).
    (MOVW_TAKE, False, "push {r4, lr}\nldr r4, =hooks+4\nbl app\nldr r0, =app+1\nstr r0, [r4]\npop {r4, pc}", True),
    # One path's unknown base does not hide another path's known one.
    (MOVW_TAKE, False, "ldr r3, =hooks+4\ncbz r1, 1f\nbic r3, r3, r2\n1: ldr r0, =app+1\nstr r0, [r3]", True),
    # An address formed by other arithmetic stays inside its object.
    (MOVW_TAKE, False, "ldr r3, =hooks+5\nbic r3, r3, #1\nldr r0, =app+1\nstr r0, [r3]", False),
])
def test_rtthread_hook_word_materialized_or_stored(tmp_path, take, setter, setup, incomplete):
    functions = {**RTTHREAD, "rt_sem_take": take, "setup": setup}
    if not setter:
        del functions["rt_object_take_sethook"]
    image, _, _ = build(tmp_path, functions, HOOK_WORDS.format(section=".bss", kind=",%nobits", initial=0))
    found = rows(image, "rtthread", CONTRACT)
    assert (found["rt_sem_take"].get("effect") == "incomplete") == incomplete
    assert "effect" not in found["rt_mutex_take"]


# The hook site reaches the word through an anchor plus an ADD immediate.
SITE_VIA_ADD = "ldr r3, =hooks\nadds r3, #4\nldr r3, [r3]\ncbz r3, 1f\npush {r4, lr}\nblx r3\npop {r4, lr}\n1: movs r0, #0"


@pytest.mark.parametrize("setup, incomplete", [
    ("push {r4, lr}\nldr r0, =app+1\nbl rt_object_take_sethook\npop {r4, pc}", True),
    ("push {r4, lr}\nmovs r0, #0\nbl rt_object_take_sethook\npop {r4, pc}", False),
])
def test_rtthread_hook_site_through_an_add_immediate(tmp_path, setup, incomplete):
    functions = {**RTTHREAD, "rt_sem_take": SITE_VIA_ADD, "setup": setup}
    image, _, _ = build(tmp_path, functions, HOOK_WORDS.format(section=".bss", kind=",%nobits", initial=0))
    assert (rows(image, "rtthread", CONTRACT)["rt_sem_take"].get("effect") == "incomplete") == incomplete


# A tail branch to the setter forwards whatever its caller passed.
def test_setter_reached_by_a_tail_branch_from_another_function(tmp_path):
    functions = {**THREADX, **SETTER, "my_notify": "b.w _tx_semaphore_put_notify",
                 "setup": "push {r4, lr}\nmov r1, r2\nbl my_notify\npop {r4, pc}"}
    image, _, _ = build(tmp_path, functions)
    assert rows(image, "threadx", CONTRACT)["_txe_semaphore_put"].get("effect") == "incomplete"


# A refused row (two service names at one address) keeps its refusal and
# lists no hooks: the refusal already makes its caller incomplete.
def test_refused_call_lists_no_hooks(tmp_path):
    functions = {**THREADX, **SETTER,
                 "setup": "push {r4, lr}\nldr r1, =app+1\nbl _tx_semaphore_put_notify\npop {r4, pc}"}
    del functions["_txe_semaphore_put"]
    functions["app"] = functions["app"].replace("_txe_semaphore_put", "_tx_semaphore_put")
    raw = ".global _txe_semaphore_put\n.thumb_set _txe_semaphore_put, _tx_semaphore_put\n"
    image, _, _ = build(tmp_path, functions, raw)
    profile = next(p for p in PROFILES if p.name == "threadx")
    image._service_caller_facts = None
    workload = infer(image, profile, CONTRACT)
    put, = [call for call in workload.calls.values() if call.service in ("_tx_semaphore_put", "_txe_semaphore_put")]
    assert put.refusal == "ambiguous_service_alias"
    assert put.hooks == () and "effect" not in put.report()


# A task whose walk reaches the hooked call only through a forwarding helper
# (the walk stops at the helper's call) still has no complete call walk.
def test_task_walk_through_a_forwarded_hooked_call_is_incomplete(tmp_path):
    functions = {**THREADX, **SETTER,
                 "_tx_thread_create": "movs r0, #0",
                 "worker": "push {r4, lr}\nldr r0, =0x20000000\nbl fwd\npop {r4, pc}",
                 "setup": "push {r4, lr}\nldr r0, =0x20000000\nldr r1, =worker+1\nbl _tx_semaphore_put_notify\n"
                          "ldr r0, =0x20000100\nmovs r1, #0\nldr r2, =worker+1\nbl _tx_thread_create\npop {r4, pc}"}
    image, _, _ = build(tmp_path, functions, FORWARDER)
    found = report(image, "threadx", CONTRACT)
    task, = found["tasks"]
    assert task["entry"] == "worker"
    assert task["complete_call_walk"] is False
