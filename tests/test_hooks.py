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
