"""The catalog's three row files keep one strict format that Python and the LLVM plugin both read."""
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from firminspector.linked import catalog
from firminspector.linked.catalog import Layer, Param, api, layers, parse_facts, timeout_operand, type_bytes
from firminspector.linked.workload import arguments
from firminspector.linked.workload.arguments import word_layout

KERNELS = ("threadx", "zephyr", "rtthread", "nuttx", "rtx5", "chibios")
DOCS = Path(__file__).resolve().parents[1] / "docs" / "catalog"
# Services that have no API row, and why (docs/catalog/apis-evidence.md lists each with its definition).
NO_API_ROW = {
    ("nuttx", "sem_open"): "variadic", ("nuttx", "nxsem_open"): "variadic", ("nuttx", "mq_open"): "variadic",
    ("nuttx", "nxmq_open"): "variadic", ("nuttx", "file_mq_open"): "variadic",
    ("nuttx", "nxevent_open"): "variadic", ("nuttx", "sigqueue"): "union sigval passed by value",
    ("nuttx", "nxsig_queue"): "union sigval passed by value", ("nuttx", "mallinfo"): "aggregate return",
    ("nuttx", "kmm_mallinfo"): "aggregate return", ("nuttx", "mm_mallinfo"): "aggregate return",
    ("zephyr", "sys_timepoint_calc"): "aggregate return", ("zephyr", "sys_timepoint_timeout"): "aggregate return",
    ("chibios", "chDelegateCallVeneer"): "variadic",
}


def text(name):
    return files(catalog.__name__).joinpath(name).read_text(encoding="utf-8")


def services(kernel):
    return {s.name for p in catalog.PROFILES if p.name == kernel for s in p.services}


def operands():
    rows = []
    for line in text("operands.def").splitlines():
        kind, kernel, symbol, index = re.fullmatch(r"(ENTRY|WAIT|TIMEOUT)\((\w+), (\w+), (\d+)\)", line).groups()
        rows.append((kind, kernel, symbol, int(index)))
    return rows


def pairs(kernel, layer):
    """The (outer, inner) pairs a LAYER row resolves to: both symbols are services or have API rows."""
    known = services(kernel) | {symbol for k, symbol in catalog._APIS if k == kernel}
    if "%" not in layer.outer:
        return [(layer.outer, layer.inner)] if {layer.outer, layer.inner} <= known else []
    head, tail = layer.outer.split("%")
    inner_head, inner_tail = layer.inner.split("%")
    out = []
    for name in sorted(known):
        if name.startswith(head) and name.endswith(tail) and len(name) > len(head) + len(tail):
            middle = name[len(head):len(name) - len(tail)]
            if inner_head + middle + inner_tail in known:
                out.append((name, inner_head + middle + inner_tail))
    return out


# Every line of every row file is one fullmatch row: no comments, no blank lines, no stray spaces.
@pytest.mark.parametrize("name", ["services.def", "operands.def", "apis.def"])
def test_row_files_are_strict(name):
    content = text(name)
    assert content.endswith("\n") and "\n\n" not in content and "\r" not in content
    for line in content.splitlines():
        assert catalog._ROW.fullmatch(line), line
        assert line == line.strip() and "//" not in line and "/*" not in line and not line.startswith("#")
        assert line.count('"') in (0, 2), line


# RTOS rows name exactly the three anchors Detection.cpp expands, and a symbol is a
# service of at most one subsystem (two rows would be an ambiguous_service_alias).
def test_services_rows():
    anchored = set()
    for line in text("services.def").splitlines():
        kind, kernel, first, rest = catalog._ROW.fullmatch(line).groups()
        if kind == "RTOS":
            assert len([first, *rest.split(", ")]) == 3 and kernel not in anchored, line
            assert all(re.fullmatch(r"\w+", a) for a in rest.split(", ")), line
            anchored.add(kernel)
        else:
            assert kind == "SERVICES" and re.fullmatch(r'"\w+( \w+)*"', rest), line
    assert anchored == set(KERNELS)
    for profile in catalog.PROFILES:
        names = [s.name for s in profile.services]
        assert len(names) == len(set(names)), profile.name


# The design's core subsystem names are used wherever a kernel has such a service.
def test_subsystem_vocabulary():
    core = {"thread", "scheduler", "semaphore", "mutex", "queue", "event", "timer", "memory"}
    extras = {
        "threadx": {"trace"},
        "zephyr": {"condvar", "poll", "futex", "userspace", "fatal"},
        "rtthread": {"critical", "condvar", "signal", "completion", "waitqueue", "object"},
        "nuttx": {"rwlock", "spinlock", "condvar", "barrier", "signal", "io", "irq", "net"},
        "rtx5": {"kernel", "thread_flags", "safety"},
        "chibios": {"condvar", "message", "system", "registry", "delegate", "cache", "factory", "measurement",
                    "fault", "trace"},
    }
    for profile in catalog.PROFILES:
        if profile.name in extras:
            assert {s.subsystem for s in profile.services} == core | extras[profile.name], profile.name


# FreeRTOS rows are byte-identical to the rows before catalog train 1.
def test_freertos_rows_are_unchanged():
    for name, count, digest in [
            ("services.def", 10, "4c2d6fe4339f04b0cad9def1006810596d1aaeb55c6aaf80a24e8a90475a57c0"),
            ("operands.def", 18, "5f5b94b53b9c4a9d5b55d9c464203690040dbd48ea86c54545725f684962bf46")]:
        rows = [line for line in text(name).splitlines() if "(freertos," in line]
        assert len(rows) == count and sha256(("\n".join(rows) + "\n").encode()).hexdigest() == digest
    assert not [key for key in catalog._APIS if key[0] == "freertos"]


# Spot rows from the design: the dropped nxsched_yield, the added nxsem_wait, _txe_ wrappers and RTX5 handlers.
def test_train_one_rows():
    assert "nxsched_yield" not in services("nuttx") and "nxsem_wait" in services("nuttx")
    assert {"_txe_semaphore_get", "_txe_queue_send", "_txe_event_flags_get"} <= services("threadx")
    assert {"svcRtxSemaphoreAcquire", "isrRtxSemaphoreAcquire"} <= services("rtx5")
    assert "k_yield" not in services("zephyr") and "z_impl_k_yield" in services("zephyr")
    anchors = {p.name: p.anchors for p in catalog.PROFILES}
    assert anchors["zephyr"] == ("z_prep_c", "z_thread_entry", "z_impl_k_thread_abort")
    assert anchors["threadx"] == ("_tx_thread_shell_entry", "_tx_thread_timeout", "_tx_timer_expiration_process")
    assert anchors["rtthread"] == ("rt_schedule", "rt_object_init", "rt_object_detach")
    assert anchors["rtx5"] == ("osRtxTick_Handler", "osRtxPendSV_Handler", "osRtxThreadDispatch")


# A task creator is ENTRY only, never a service, on every kernel (docs/catalog/README.md).
def test_task_creators_are_not_services():
    creators = [(kernel, symbol) for kind, kernel, symbol, _ in operands() if kind == "ENTRY"]
    assert len(creators) == 29 and ("rtx5", "svcRtxThreadNew") in creators
    for kernel, symbol in creators:
        assert symbol not in services(kernel), symbol


# WAIT names a service's zero-means-poll timeout, TIMEOUT any other timeout of a blocking
# service, and ENTRY a creator's function pointer, at a parameter that exists in the symbol's API row.
def test_operands_match_api_rows():
    for kind, kernel, symbol, index in operands():
        if kernel == "freertos":
            assert kind != "TIMEOUT", symbol
            continue
        params = api(kernel, symbol)
        assert params is not None and index < len(params), (kind, symbol)
        if kind in ("WAIT", "TIMEOUT"):
            assert symbol in services(kernel)
            assert params[index].cls == "w" or type_bytes(kernel, params[index].cls), (symbol, params[index])
        else:
            assert params[index].cls == "p", (symbol, params[index])


# Every service of the six kernels has an API row unless its prototype cannot be expressed.
def test_every_service_has_an_api_row():
    missing = {(p.name, s.name) for p in catalog.PROFILES if p.name in KERNELS for s in p.services
               if api(p.name, s.name) is None}
    assert missing == set(NO_API_ROW)


def test_api_classes_and_type_rows():
    used = set()
    for (kernel, symbol), params in catalog._APIS.items():
        assert kernel in KERNELS
        for param in params:
            assert param.cls in ("p", "w", "d") or type_bytes(kernel, param.cls) in (4, 8), (symbol, param)
            if param.cls not in ("p", "w", "d"):
                used.add((kernel, param.cls))
    assert used == set(catalog._TYPES)
    assert type_bytes("zephyr", "k_timeout_t") == 8 and type_bytes("nuttx", "sclock_t") == 4
    assert type_bytes("chibios", "sysinterval_t") == 4 and type_bytes("zephyr", "sclock_t") is None
    assert api("zephyr", "z_impl_k_sem_take") == (Param("sem", "p"), Param("timeout", "k_timeout_t"))
    assert api("zephyr", "nonexistent") is None and api("freertos", "xQueueReceive") is None


def layer_evidence(kinds=False):
    """``{(kernel, outer, inner): forwards}`` from the evidence document's LAYER tables.

    With ``kinds``, ``{(kernel, outer, inner): kind}`` instead: the kind of the row the pair is listed under.
    """
    doc = (DOCS / "apis-evidence.md").read_text(encoding="utf-8")
    rows = {}
    for kernel, section in re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", doc, re.M | re.S):
        for kind, outer, inner, forwards in re.findall(
                r"^\| `(call|trap|inward) [^`]+` \| `(\w+)` → `(\w+)` \| (yes|no) \| .+ \|$", section, re.M):
            assert (kernel, outer, inner) not in rows, (outer, inner)
            rows[kernel, outer, inner] = kind if kinds else forwards == "yes"
    return rows


# Design §1: a call or trap LAYER row has no direction of its own. A pair whose outer
# forwards its leading parameters (evidence: "yes") may be followed outward, so the classes
# of those positions agree. A call pair that does not ("no") is inward only: it must never
# lie on an outward path from a catalog service, and no % or trap row may contain one. An
# inward row is never followed outward, so its inner may be a service; it exists because its
# outer does not forward, or passes a value of its own where its inner takes more parameters.
def test_layers_resolve_and_follow_their_direction():
    evidence, kinds = layer_evidence(), layer_evidence(kinds=True)
    resolved_all = set()
    for kernel in KERNELS:
        for layer in layers(kernel):
            resolved = pairs(kernel, layer)
            assert resolved, layer
            assert layer.edge == ("trap" if layer.kind == "trap" else "call")
            assert layer.outward == (layer.kind != "inward")
            for outer, inner in resolved:
                a, b = api(kernel, outer), api(kernel, inner)
                assert a is not None and b is not None, (outer, inner)
                forwards = evidence[kernel, outer, inner]
                assert kinds[kernel, outer, inner] == layer.kind, (layer, outer)
                if "%" in layer.outer or layer.kind == "trap":
                    assert forwards, (layer, outer)
                if layer.kind == "inward":
                    assert "%" not in layer.outer and (not forwards or len(a) < len(b)), layer
                if forwards:
                    n = min(len(a), len(b))
                    assert [p.cls for p in a[:n]] == [p.cls for p in b[:n]], (outer, inner)
                if layer.kind == "trap":
                    assert a == b, (outer, inner)
                resolved_all.add((kernel, outer, inner))
    assert resolved_all == set(evidence)
    assert len(resolved_all) == 341 and sum(not f for f in evidence.values()) == 33
    assert sorted(kinds.values()).count("inward") == 16
    # Walk outward from every service: wrappers of it, wrappers of those, and so on. Inward rows are never followed.
    for kernel in KERNELS:
        frontier, seen = set(services(kernel)), set()
        while frontier:
            name = frontier.pop()
            for (k, outer, inner), forwards in evidence.items():
                if k == kernel and inner == name and (outer, inner) not in seen and kinds[k, outer, inner] != "inward":
                    assert forwards, f"inward-only pair {outer} -> {inner} is reachable outward from a service"
                    seen.add((outer, inner))
                    frontier.add(outer)
    # The design's inward examples (§1) are catalogued, and their callees are not services.
    for kernel, outer, inner in [("zephyr", "z_impl_k_thread_create", "thread_schedule_new"),
                                 ("rtthread", "rt_mq_recv", "_rt_mq_recv"),
                                 ("rtthread", "rt_mq_send_wait", "_rt_mq_send_wait")]:
        assert evidence[kernel, outer, inner] is False and inner not in services(kernel)
    assert evidence["rtthread", "rt_mq_recv_prio", "_rt_mq_recv"] is True
    assert [p.cls for p in api("rtthread", "rt_mq_recv")] == ["p", "p", "w", "w"]
    assert [p.cls for p in api("rtthread", "_rt_mq_recv")] == ["p", "p", "w", "p", "w", "w"]
    assert layers("rtx5")[-1] == Layer("call", "os%", "isrRtx%") and layers("freertos") == ()
    assert ("osThreadTerminateZone", "svcRtxThreadTerminateZone") not in {
        (layer.outer, layer.inner) for layer in layers("rtx5")}


# A wrapper's WAIT row stands on its callee's: across a forwarding pair whose inner is a
# service, both have a WAIT row at the same index (for example _txe_semaphore_get and
# _tx_semaphore_get, or chBSemWaitTimeout and chSemWaitTimeout).
def test_wait_rows_agree_across_forwarding_layers():
    checked = 0
    kinds = layer_evidence(kinds=True)
    for (kernel, outer, inner), forwards in layer_evidence().items():
        index = catalog.wait_operand(kernel, outer)
        if forwards and kinds[kernel, outer, inner] != "inward" and index is not None and inner in services(kernel):
            assert catalog.wait_operand(kernel, inner) == index, (outer, inner)
            checked += 1
    assert checked == 36
    # TIMEOUT rows too: a forwarding wrapper names its timeout at the inner service's index, and a
    # wrapper of a service whose zero still blocks (TIMEOUT) cannot itself poll at zero (WAIT).
    timeouts = 0
    for (kernel, outer, inner), forwards in layer_evidence().items():
        if not forwards or kinds[kernel, outer, inner] == "inward" or not {outer, inner} <= services(kernel):
            continue
        mine = catalog.wait_operand(kernel, outer), timeout_operand(kernel, outer)
        theirs = catalog.wait_operand(kernel, inner), timeout_operand(kernel, inner)
        if mine[1] is not None or theirs[1] is not None:
            assert not (mine[0] is not None and theirs[1] is not None), (outer, inner)
            if theirs != (None, None):
                assert mine != (None, None) and next(i for i in mine if i is not None) == next(
                    i for i in theirs if i is not None), (outer, inner)
            timeouts += 1
    assert timeouts == 2  # chCondWaitTimeout -> chCondWaitTimeoutS and chMsgWaitTimeout -> chMsgWaitTimeoutS
    # The ChibiOS inline timeout wrappers: WAIT at the timeout, which reaches a WAIT service unchanged.
    for wrapper, inner, index in [("chBSemWaitTimeout", "chSemWaitTimeout", 1),
                                  ("chFifoTakeObjectTimeout", "chGuardedPoolAllocTimeout", 1),
                                  ("chFifoReceiveObjectTimeout", "chMBFetchTimeout", 2),
                                  ("chJobGetTimeout", "chGuardedPoolAllocTimeout", 1)]:
        for suffix in ("", "S"):
            assert catalog.wait_operand("chibios", wrapper + suffix) == index
            assert catalog.wait_operand("chibios", inner + suffix) == index
            assert api("chibios", wrapper + suffix)[index] == Param("timeout", "sysinterval_t")


def readme_operand_rows():
    """``{(kernel, kind, symbol): (index, why)}`` from the catalog notes' train-3 operand table."""
    doc = (DOCS / "README.md").read_text(encoding="utf-8")
    rows = {}
    for kernel, kind, symbol, index, why in re.findall(
            r"^\| (\w+) \| (WAIT|TIMEOUT) `(\w+)` \| (\d+) \| (.+) \|$", doc, re.M):
        assert (kernel, kind, symbol) not in rows, symbol
        rows[kernel, kind, symbol] = int(index), why
    return rows


# Catalog train 3: every TIMEOUT row, and every WAIT row it added, is in the catalog notes with the
# index and a source line that says why zero does (WAIT) or does not (TIMEOUT) make the call poll.
def test_train_three_operands_are_documented():
    documented = readme_operand_rows()
    timeouts = {(kernel, "TIMEOUT", symbol): index for kind, kernel, symbol, index in operands() if kind == "TIMEOUT"}
    assert len(timeouts) == 24 and set(timeouts) <= set(documented)
    for (kernel, kind, symbol), (index, why) in documented.items():
        loaded = (catalog.wait_operand if kind == "WAIT" else timeout_operand)(kernel, symbol)
        assert loaded == index, (symbol, loaded, index)
        assert symbol in services(kernel) and re.search(r"\w[\w./-]*\.(c|h):\d+", why), (symbol, why)
    assert {key for key in documented if key[1] == "WAIT"} == {
        ("rtthread", "WAIT", name) for name in ("rt_completion_wait", "rt_completion_wait_noisr", "rt_completion_wait_flags",
                                                 "rt_completion_wait_flags_noisr", "rt_data_queue_push",
                                                 "rt_data_queue_pop")}
    # The blocking waits the round-1 critic listed all have an operand row now.
    for kernel, names in {
            "nuttx": "nxmutex_timedlock nxrmutex_timedlock file_mq_ticksend file_mq_tickreceive net_sem_timedwait "
                     "net_sem_timedwait_uninterruptible net_mutex_timedlock poll epoll_wait epoll_pwait",
            "zephyr": "z_impl_k_condvar_wait z_impl_k_futex_wait sys_sem_take k_mbox_put k_work_poll_submit "
                      "k_work_poll_submit_to_queue",
            "rtthread": "rt_completion_wait rt_completion_wait_noisr rt_completion_wait_flags_noisr rt_condvar_timedwait "
                        "rt_data_queue_push rt_data_queue_pop",
            "chibios": "chCondWaitTimeout chCondWaitTimeoutS chMsgWaitTimeout chMsgWaitTimeoutS chPipeReadTimeout "
                       "chPipeWriteTimeout chSchGoSleepTimeoutS"}.items():
        for name in names.split():
            assert (catalog.wait_operand(kernel, name), timeout_operand(kernel, name)).count(None) == 1, name


# Catalog train 3 absorbed FirmBOLT's staged.def rows unchanged and added the inward rows the
# ChibiOS queue, condvar and message waits and the Zephyr work-queue calls need.
def test_train_three_rows():
    assert api("zephyr", "z_pend_curr") == (Param("lock", "p"), Param("key", "k_spinlock_key_t"), Param("wait_q", "p"),
                                            Param("timeout", "k_timeout_t"))
    assert type_bytes("zephyr", "k_spinlock_key_t") == 4
    assert api("rtx5", "ThreadFlagsCheck") == (Param("thread", "p"), Param("flags", "w"), Param("options", "w"))
    assert api("nuttx", "iob_allocwait") == (Param("throttled", "w"), Param("timeout", "w"))
    assert api("rtthread", "_waitq_inqueue") is not None and api("rtthread", "_thread_sleep") == (Param("tick", "w"),)
    # Former staged rows keep the order FirmBOLT read them in: before the kernel's other LAYER rows.
    assert layers("zephyr")[0] == Layer("call", "z_impl_k_sleep", "z_tick_sleep")
    assert layers("chibios")[:2] == (Layer("call", "chEvtBroadcastFlags", "chEvtBroadcastFlagsI"),
                                     Layer("call", "chGuardedPoolAllocTimeoutS", "chSemWaitTimeoutS"))
    assert layers("nuttx")[0] == Layer("call", "clock_gettime", "nxclock_gettime")
    assert layers("rtx5")[:3] == (Layer("call", "svcRtxThreadFlagsWait", "ThreadFlagsCheck"),
                                  Layer("call", "svcRtxEventFlagsWait", "EventFlagsCheck"),
                                  Layer("call", "svcRtxThreadFeedWatchdog", "osRtxThreadWatchdogInsert"))
    inward = {(kernel, layer.outer, layer.inner) for kernel in KERNELS for layer in layers(kernel) if layer.kind == "inward"}
    assert inward == {
        ("chibios", "chMBPostTimeoutS", "chThdEnqueueTimeoutS"), ("chibios", "chMBPostAheadTimeoutS", "chThdEnqueueTimeoutS"),
        ("chibios", "chMBFetchTimeoutS", "chThdEnqueueTimeoutS"), ("chibios", "chPipeWriteTimeout", "chThdSuspendTimeoutS"),
        ("chibios", "chPipeReadTimeout", "chThdSuspendTimeoutS"), ("chibios", "chCondWaitTimeoutS", "chSchGoSleepTimeoutS"),
        ("chibios", "chMsgWaitTimeoutS", "chSchGoSleepTimeoutS"),
        ("zephyr", "k_work_schedule", "k_work_schedule_for_queue"),
        ("zephyr", "k_work_reschedule", "k_work_reschedule_for_queue"),
        ("zephyr", "k_work_poll_submit", "k_work_poll_submit_to_queue"),
        *{("rtthread", f"rt_{q}_send{s}", f"rt_{q}_send_wait{s}") for q in ("mb", "mq") for s in ("", "_interruptible",
                                                                                                "_killable")}}
    # Their callees are services that rules start from, which a call row could not reach inward safely.
    for kernel, _, inner in inward:
        assert inner in services(kernel)


def test_parse_facts():
    apis, types, rows = parse_facts('API(k, f, "a:p b:w c:t")\nAPI(k, g, "")\nTYPE(k, t, 8, "when x")\n'
                                    'LAYER(k, call, "f g")\nLAYER(k, trap, "x% y%")')
    assert apis == {("k", "f"): (Param("a", "p"), Param("b", "w"), Param("c", "t")), ("k", "g"): ()}
    assert types == {("k", "t"): 8}
    assert rows == {"k": (Layer("call", "f", "g"), Layer("trap", "x%", "y%"))}
    # The catalog's own file parses to the module's tables, so staged rows move upstream unchanged.
    assert parse_facts(text("apis.def")) == (catalog._APIS, catalog._TYPES, catalog._LAYERS)
    for bad in ['API(k, f, "a:p")\n\nAPI(k, g, "")', 'API(k, f, "a:p") // note', 'API(k, f, "a")',
                'API(k, f, "a:p a:w")', 'API(k, f, "a:p")\nAPI(k, f, "b:p")', 'API(k, f, "a:p  b:w")',
                'TYPE(k, t, 0, "x")', 'TYPE(k, t, 4)', 'TYPE(k, w, 4, "x")', 'LAYER(k, jump, "f g")',
                'LAYER(k, call, "f% g")', 'LAYER(k, call, "f")', 'RULE(k, f, "x")', 'API(k, f, a:p)',
                'LAYER(k, call, "f g")\nLAYER(k, call, "f g")',
                'LAYER(threadx, call, "_txe_% _tx_%")\nLAYER(threadx, call, "_txe_% _tx_%")']:
        with pytest.raises(ValueError):
            parse_facts(bad)
    # The same pair under the other kind, or in another kernel, is a different row.
    assert len(parse_facts('LAYER(k, call, "f g")\nLAYER(k, trap, "f g")\nLAYER(j, call, "f g")')[2]) == 2
    # An inward row is a call followed only from outer to inner; it names no %, and a pair is not both.
    _, _, rows = parse_facts('LAYER(k, inward, "f g")\nLAYER(k, trap, "f g")')
    assert rows == {"k": (Layer("inward", "f", "g"), Layer("trap", "f", "g"))}
    assert (rows["k"][0].edge, rows["k"][0].outward, rows["k"][1].edge, rows["k"][1].outward) == ("call", False, "trap", True)
    assert Layer("call", "f", "g").edge == "call" and Layer("call", "f", "g").outward
    for bad in ['LAYER(k, inward, "f% g%")', 'LAYER(k, inward, "f g")\nLAYER(k, call, "f g")',
                'LAYER(k, call, "f g")\nLAYER(k, inward, "f g")', 'LAYER(k, inward, "f g")\nLAYER(k, inward, "f g")',
                'LAYER(k, Inward, "f g")']:
        with pytest.raises(ValueError):
            parse_facts(bad)


# services.def and operands.def load only when every key is unique. The plugin's
# if-chains return the first ENTRY/WAIT row while a dict keeps the last, and a
# symbol in two SERVICES rows makes every call an ambiguous_service_alias.
def test_profile_and_operand_loaders_reject_repeats():
    profiles = catalog.parse_profiles('RTOS(k, a, b, c)\nSERVICES(k, one, "f g")\nSERVICES(k, two, "h")\n'
                                      'SERVICES(j, one, "f")')
    assert profiles == (catalog.Profile("k", ("a", "b", "c"), (catalog.Service("one", "f"), catalog.Service(
        "one", "g"), catalog.Service("two", "h"))), catalog.Profile("j", (), (catalog.Service("one", "f"),)))
    for bad in ['SERVICES(k, one, "f")\nSERVICES(k, two, "f")', 'SERVICES(k, one, "f f")',
                'SERVICES(rtx5, semaphore, "osSemaphoreAcquire")\nSERVICES(rtx5, extra, "osSemaphoreAcquire")',
                'RTOS(k, a, b, c)\nRTOS(k, a, b, d)', 'RTOS(k, a, b)', 'RTOS(k, a, b, c, d)',
                'SERVICES(k, one, f)', 'SERVICES(k, one, "f  g")', 'SERVICES(k, one, "")', 'ENTRY(k, f, 0)']:
        with pytest.raises(ValueError):
            catalog.parse_profiles(bad)
    assert catalog.parse_operands('ENTRY(k, f, 3)\nWAIT(k, f, 1)\nWAIT(j, f, 0)\nTIMEOUT(j, g, 2)') == {
        ("ENTRY", "k", "f"): 3, ("WAIT", "k", "f"): 1, ("WAIT", "j", "f"): 0, ("TIMEOUT", "j", "g"): 2}
    # A symbol has a WAIT or a TIMEOUT row, never both, in either order.
    for bad in ['WAIT(k, f, 1)\nTIMEOUT(k, f, 1)', 'TIMEOUT(k, f, 1)\nWAIT(k, f, 2)', 'TIMEOUT(k, f, 1)\nTIMEOUT(k, f, 1)',
                'TIMEOUT(k, f, 01)']:
        with pytest.raises(ValueError):
            catalog.parse_operands(bad)
    for bad in ['WAIT(rtx5, osSemaphoreAcquire, 1)\nWAIT(rtx5, osSemaphoreAcquire, 0)',
                'ENTRY(k, f, 0)\nENTRY(k, f, 0)', 'CALLBACK(k, f, 0)', 'WAIT(k, f, -1)', 'WAIT(k, f, 01)',
                'WAIT(k, f, x)', 'WAIT(k, f, 1) ']:
        with pytest.raises(ValueError):
            catalog.parse_operands(bad)
    # The shipped files are what the module loaded.
    assert catalog.parse_profiles(text("services.def")) == catalog.PROFILES
    assert catalog.parse_operands(text("operands.def")) == catalog._OPERANDS


# Design §1 golden table: an oracle written down independently of the walk.
def test_word_layout_golden_table():
    def layout(kernel, symbol, sizes=None):
        params = api(kernel, symbol)
        widths = [{"p": 4, "w": 4, "d": 8}.get(p.cls) or (sizes or {}).get(p.cls) or type_bytes(kernel, p.cls)
                  for p in params]
        words = word_layout(widths)
        return {p.name: words[i] for i, p in enumerate(params)}

    def slots(word, size):
        names = [f"r{w}" if w < 4 else f"[sp+{4 * (w - 4)}]" for w in range(word, word + size // 4)]
        return ":".join(names)

    sem = layout("zephyr", "z_impl_k_sem_take")
    assert slots(*sem["timeout"]) == "r2:r3"  # r1 skipped
    assert slots(*layout("zephyr", "z_impl_k_sem_take", {"k_timeout_t": 4})["timeout"]) == "r1"
    assert slots(*layout("zephyr", "k_sleep")["timeout"]) == "r0:r1"
    timer = layout("zephyr", "z_impl_k_timer_start")
    assert slots(*timer["duration"]) == "r2:r3" and slots(*timer["period"]) == "[sp+0]:[sp+4]"
    create = layout("zephyr", "z_impl_k_thread_create")
    assert slots(*create["delay"]) == "[sp+24]:[sp+28]" and slots(*create["options"]) == "[sp+16]"  # pad [sp+20]
    flags = layout("threadx", "_tx_event_flags_get")
    assert slots(*flags["get_option"]) == "r2" and slots(*flags["wait_option"]) == "[sp+0]"
    send = layout("nuttx", "file_mq_timedsend_internal", {"sclock_t": 8})
    assert slots(*send["ticks"]) == "[sp+8]:[sp+12]" and slots(*send["abstime"]) == "[sp+0]"
    send = layout("nuttx", "file_mq_timedsend_internal")
    assert slots(*send["abstime"]) == "[sp+0]" and slots(*send["ticks"]) == "[sp+4]"
    # The walk stops at a parameter it cannot place and at an unsupported alignment.
    assert word_layout([4, None, 4]) == {0: (0, 4)}
    assert word_layout([(2, 2), (16, 16), 4]) == {0: (0, 2)}
    assert word_layout([(1, 1), (8, 8), (2, 2)]) == {0: (0, 1), 1: (2, 8), 2: (4, 2)}


class Die(SimpleNamespace):
    def get_DIE_from_attribute(self, name):
        return self.attributes[name].value


def die(tag, children=(), **attributes):
    return Die(tag=tag, attributes={k: SimpleNamespace(value=v) for k, v in attributes.items()},
               iter_children=lambda: iter(children))


# DWARF placement unwraps every parameter whose typedef is a TYPE row of the kernel,
# not only the Zephyr wait operand; other one-member structs still stop the walk.
def test_dwarf_parameters_unwrap_type_rows():
    ticks = die("DW_TAG_base_type", DW_AT_byte_size=8, DW_AT_encoding=5)
    wrapper = die("DW_TAG_structure_type", [die("DW_TAG_member", DW_AT_type=ticks, DW_AT_data_member_location=0)],
                  DW_AT_byte_size=8)
    pointer = die("DW_TAG_pointer_type", DW_AT_byte_size=4)

    def timer_start(type_name):
        named = die("DW_TAG_typedef", DW_AT_name=type_name.encode(), DW_AT_type=wrapper)
        return die("DW_TAG_subprogram", [die("DW_TAG_formal_parameter", DW_AT_type=pointer),
                                         die("DW_TAG_formal_parameter", DW_AT_type=named),
                                         die("DW_TAG_formal_parameter", DW_AT_type=named)])

    assert arguments._parameters(timer_start("k_timeout_t"), None, "zephyr") == {0: (0, 4), 1: (2, 8), 2: (4, 8)}
    assert arguments._parameters(timer_start("k_timeout_t"), 1, "zephyr") == {0: (0, 4), 1: (2, 8), 2: (4, 8)}
    assert arguments._parameters(timer_start("k_timeout_t"), None, "freertos") == {0: (0, 4)}
    assert arguments._parameters(timer_start("opaque_t"), None, "zephyr") == {0: (0, 4)}
    # The existing Zephyr wait-operand rule is unchanged for wrappers without a TYPE row.
    assert arguments._parameters(timer_start("opaque_t"), 1, "zephyr") == {0: (0, 4), 1: (2, 8)}


# Without debug types a wait operand gets a catalog position only when every
# parameter up to it is one fixed word; a TYPE width (ChibiOS sysinterval_t) may be wider.
def test_no_dwarf_wait_position():
    assert arguments._fallback("threadx", "_tx_event_flags_get", 4) == (4, 4)
    assert arguments._fallback("rtthread", "rt_mq_recv_prio", 4) == (4, 4)
    assert arguments._fallback("rtx5", "osMessageQueueGet", 3) == (3, 4)
    assert arguments._fallback("chibios", "chSemWaitTimeout", 1) is None
    assert arguments._fallback("chibios", "chMBFetchTimeout", 2) is None
    assert arguments._fallback("other", "unknown", 2) == (2, 4)


# The evidence document names every API, TYPE and LAYER row.
def test_evidence_document_covers_every_row():
    doc = (DOCS / "apis-evidence.md").read_text(encoding="utf-8")
    sections = dict(re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", doc, re.M | re.S))
    for (kernel, symbol), params in catalog._APIS.items():
        row = " ".join(f"{p.name}:{p.cls}" for p in params) or "(none)"
        assert re.search(rf"^\| `{symbol}` \([^)]*\) \| `{re.escape(row)}` \| [^|]*:\d+", sections[kernel], re.M), symbol
    for kernel, name in catalog._TYPES:
        assert f"| `{name}` | {catalog._TYPES[kernel, name]} |" in sections[kernel]
    for kernel in KERNELS:
        for layer in layers(kernel):
            for outer, inner in pairs(kernel, layer):
                assert f"`{outer}` → `{inner}`" in sections[kernel], (outer, inner)
    for (kernel, symbol), reason in NO_API_ROW.items():
        assert f"| `{symbol}` | {reason} |" in sections[kernel]


VEHICLES = Path("/data/rtos-build")
ELFS = {
    "threadx": ["threadx-vehicle/out/threadx-vehicle-O0.elf", "threadx-vehicle/out/threadx-vehicle-O2.elf",
                "threadx-vehicle/out/threadx-vehicle-O0-noerrcheck.elf", "threadx-vehicle/out/threadx-vehicle-lto.elf"],
    "zephyr": ["zephyr-vehicle/out/zephyr-vehicle-O0.elf", "zephyr-vehicle/out/zephyr-vehicle-O2.elf",
               "zephyr-vehicle/out/lto/zephyr-vehicle-lto-O2.elf"],
    "rtthread": ["rtthread-vehicle/out/rtthread-vehicle-O0.elf", "rtthread-vehicle/out/rtthread-vehicle-O2.elf",
                 "rtthread-vehicle/out/rtthread-vehicle-lto.elf"],
    "nuttx": ["nuttx-vehicle/out/elf/nuttx-vehicle-qemu-O0.elf", "nuttx-vehicle/out/elf/nuttx-vehicle-qemu-O2.elf",
              "nuttx-vehicle/out/elf/nuttx-vehicle-f429-O0.elf", "nuttx-vehicle/out/elf/nuttx-vehicle-f429-O2.elf"],
    "rtx5": ["rtx5-vehicle/out/rtx5-vehicle-O0.elf", "rtx5-vehicle/out/rtx5-vehicle-O2.elf",
             "rtx5-vehicle/out/rtx5-vehicle-lto-O2.elf"],
    "chibios": ["chibios-vehicle/out/chibios-vehicle-O0.elf", "chibios-vehicle/out/chibios-vehicle-O2.elf",
                "chibios-vehicle/out/chibios-vehicle-lto.elf"],
}
_TYPEDEFS = {"DW_TAG_typedef", "DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type",
             "DW_TAG_atomic_type"}


def dwarf_class(die, kernel):
    """The catalog class of a DWARF type, by the rule of docs/catalog/apis-evidence.md; None for an aggregate."""
    while die is not None and die.tag in _TYPEDEFS:
        if die.tag == "DW_TAG_typedef":
            name = die.attributes["DW_AT_name"].value.decode()
            if type_bytes(kernel, name) is not None:
                return name
        die = die.get_DIE_from_attribute("DW_AT_type") if "DW_AT_type" in die.attributes else None
    if die is None:
        return None
    if die.tag in ("DW_TAG_pointer_type", "DW_TAG_array_type", "DW_TAG_subroutine_type"):
        return "p"
    if die.tag in ("DW_TAG_base_type", "DW_TAG_enumeration_type"):
        size = die.attributes["DW_AT_byte_size"].value
        return "w" if size <= 4 else "d" if size == 8 else None
    return None


def dwarf_prototypes(path, kernel, wanted):
    """``{name: [(params, variadic, aggregate return, declaration), ...]}`` for prototyped subprograms."""
    from elftools.elf.elffile import ELFFile
    found = {}
    with open(path, "rb") as source:
        info = ELFFile(source).get_dwarf_info(relocate_dwarf_sections=False)
        for unit in info.iter_CUs():
            for die in unit.get_top_DIE().iter_children():
                if die.tag != "DW_TAG_subprogram" or "DW_AT_name" not in die.attributes:
                    continue
                name = die.attributes["DW_AT_name"].value.decode(errors="replace")
                if name not in wanted:
                    continue
                params, variadic = [], False
                for child in die.iter_children():
                    if child.tag == "DW_TAG_formal_parameter":
                        label = child.attributes.get("DW_AT_name")
                        params.append((label.value.decode() if label else None,
                                       dwarf_class(child.get_DIE_from_attribute("DW_AT_type"), kernel)))
                    elif child.tag == "DW_TAG_unspecified_parameters":
                        variadic = True
                if not params and not variadic and "DW_AT_prototyped" not in die.attributes:
                    continue
                # AAPCS returns any struct or union wider than a word in memory, through a hidden r0 pointer.
                result = die.get_DIE_from_attribute("DW_AT_type") if "DW_AT_type" in die.attributes else None
                while result is not None and result.tag in _TYPEDEFS:
                    result = result.get_DIE_from_attribute("DW_AT_type") if "DW_AT_type" in result.attributes else None
                aggregate = result is not None and result.tag in ("DW_TAG_structure_type", "DW_TAG_union_type") \
                    and result.attributes["DW_AT_byte_size"].value > 4
                found.setdefault(name, []).append((tuple(params), variadic, aggregate,
                                                   "DW_AT_declaration" in die.attributes))
    return found


@pytest.fixture(scope="module")
def vehicle_prototypes():
    missing = [VEHICLES / path for paths in ELFS.values() for path in paths if not (VEHICLES / path).is_file()]
    if missing:
        pytest.skip(f"vehicle ELF {missing[0]} is absent (built by the RTOS vehicle scripts under {VEHICLES})")
    prototypes = {}
    for kernel, paths in ELFS.items():
        wanted = {s.name for s in next(p for p in catalog.PROFILES if p.name == kernel).services}
        wanted |= {symbol for k, symbol in catalog._APIS if k == kernel}
        for path in paths:
            for name, dies in dwarf_prototypes(VEHICLES / path, kernel, wanted).items():
                prototypes.setdefault((kernel, name), []).extend((Path(path).stem, *die) for die in dies)
    return prototypes


# Every API row agrees with every prototyped DWARF subprogram of its name in the six
# vehicles' -g ELFs: count, names where DWARF has them, and classes. The services
# without a row are variadic, return an aggregate, or take a union by value there.
def test_api_rows_agree_with_vehicle_dwarf(vehicle_prototypes):
    for (kernel, name), dies in vehicle_prototypes.items():
        row = api(kernel, name)
        for elf, params, variadic, aggregate, _ in dies:
            if row is None:
                reason = NO_API_ROW[kernel, name]
                assert {"variadic": variadic, "aggregate return": aggregate,
                        "union sigval passed by value": any(cls is None for _, cls in params)}[reason], (name, elf)
                continue
            assert not variadic and not aggregate and len(params) == len(row), (name, elf, params)
            for (label, cls), param in zip(params, row):
                assert cls == param.cls and label in (None, param.name), (name, elf, params)


# The evidence document's DWARF column names exactly the ELFs whose DWARF describes each row.
def test_evidence_dwarf_column_matches_vehicle_dwarf(vehicle_prototypes):
    doc = (DOCS / "apis-evidence.md").read_text(encoding="utf-8")
    sections = dict(re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", doc, re.M | re.S))
    for (kernel, symbol) in catalog._APIS:
        cell = re.search(rf"^\| `{symbol}` \([^)]*\) \| `[^`]*` \| .* \| ([^|]*) \|$", sections[kernel], re.M).group(1)
        dies = vehicle_prototypes.get((kernel, symbol), [])
        elfs = {elf for elf, *_ in dies}
        if not elfs:
            assert cell == "source only", symbol
        else:
            declared = all(die[-1] for die in dies if die[0] in elfs)
            prefix = "declaration DIE in " if declared else ""
            assert cell == prefix + ", ".join(sorted(elfs)), symbol


def not_services():
    """``{(kernel, symbol): (reason, evidence)}`` from docs/catalog/not-services.md."""
    doc = (DOCS / "not-services.md").read_text(encoding="utf-8")
    reasons = dict(re.findall(r"^\| (\w+) \| ([A-Z][^|]+) \|$", doc, re.M))
    rows = {}
    for kernel, section in re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", doc, re.M | re.S):
        for symbol, reason, evidence in re.findall(r"^\| `(\w+)` \| (\w+) \| (.+) \|$", section, re.M):
            assert (kernel, symbol) not in rows and reason in reasons, (kernel, symbol, reason)
            rows[kernel, symbol] = reason, evidence
    return reasons, rows


# A name in not-services.md is not catalogued, has a defined reason, and cites a source line.
def test_not_services_rows():
    reasons, rows = not_services()
    assert set(reasons) == {"macro", "inline", "callback", "helper", "driver", "internal", "anchor", "hook", "entry"}
    for (kernel, symbol), (reason, evidence) in rows.items():
        assert kernel in KERNELS and symbol not in services(kernel), (kernel, symbol)
        assert catalog.entry_operand(kernel, symbol) is None and catalog.wait_operand(kernel, symbol) is None
        assert timeout_operand(kernel, symbol) is None
        assert re.search(r"\w[\w./-]*\.(c|h|S):\d+|services\.def", evidence), (symbol, evidence)
        if reason == "anchor":
            assert symbol in next(p.anchors for p in catalog.PROFILES if p.name == kernel)


# Services whose job is to run application code stay out of SERVICES (the verified rule for
# chEvtDispatch): a service call is not a walk edge, so the code would be hidden from the task.
def test_callback_running_functions_are_not_services():
    _, rows = not_services()
    expected = {("nuttx", n) for n in ("pthread_once", "exit", "pthread_exit", "pthread_cancel", "pthread_testcancel",
                                        "pthread_cleanup_pop")}
    expected |= {("zephyr", n) for n in ("k_thread_foreach", "k_thread_foreach_unlocked", "k_work_queue_run")}
    expected |= {("rtthread", "rt_object_for_each"), ("rtthread", "rt_custom_object_destroy")}
    expected |= {("chibios", n) for n in ("chEvtDispatch", "chDelegateDispatch", "chDelegateDispatchTimeout",
                                          "chCacheGetObject", "chCacheReadObject", "chCacheWriteObject",
                                          "chJobDispatch", "chJobDispatchTimeout")}
    assert {key for key, (reason, _) in rows.items() if reason == "callback"} == expected
    # Optional notification hooks do not exclude a service; workload.hooks marks a call to one incomplete
    # when the image registers the hook (docs/catalog/README.md, "Notification hooks").
    assert {"_tx_semaphore_put", "_tx_queue_send", "_tx_event_flags_set"} <= services("threadx")
    assert "rt_data_queue_push" in services("rtthread") and "z_impl_k_timer_stop" in services("zephyr")


VEHICLE_CALLS = VEHICLES / "research" / "vehicles.json"


def vehicle_call_name(text):
    """The symbol a vehicles.json services_called entry stands for: after '->' if present, else its first word."""
    part = text.split("->")[-1]
    return re.search(r"[A-Za-z_]\w*", part).group(0)


# Every kernel call a test vehicle makes is a service, an ENTRY creator, or listed in
# not-services.md with a reason (review of catalog train 1: nothing called goes unreviewed).
def test_vehicle_calls_are_catalogued_or_listed():
    if not VEHICLE_CALLS.is_file():
        pytest.skip(f"{VEHICLE_CALLS} is absent (written by the RTOS vehicle research under {VEHICLES})")
    import json
    _, rows = not_services()
    missing, called = [], set()
    for vehicle in json.loads(VEHICLE_CALLS.read_text(encoding="utf-8")):
        kernel = vehicle["kernel"]
        for subsystem in vehicle["vehicle"]["subsystems"]:
            for text in subsystem["services_called"]:
                name = vehicle_call_name(text)
                called.add((kernel, name))
                if not (name in services(kernel) or catalog.entry_operand(kernel, name) is not None
                        or (kernel, name) in rows):
                    missing.append((kernel, subsystem["subsystem"], name))
    assert not missing
    assert set(rows) <= called, sorted(set(rows) - called)
    assert vehicle_call_name("tx_thread_create -> _txe_thread_create (in tx_application_define)") == \
        "_txe_thread_create"
    assert vehicle_call_name("spin_lock (inline)") == "spin_lock"


CXX = r'''
#include <cstdio>
#include <cstring>
struct Profile { const char *Name, *Anchors[3]; };
static const Profile Profiles[] = {
#define RTOS(ID, A, B, C) {#ID, {#A, #B, #C}},
#define SERVICES(ID, GROUP, NAMES)
#include "catalog/services.def"
#undef SERVICES
#undef RTOS
};
struct Group { const char *Kernel, *Name, *Symbols; };
static const Group Groups[] = {
#define RTOS(ID, A, B, C)
#define SERVICES(ID, GROUP, NAMES) {#ID, #GROUP, NAMES},
#include "catalog/services.def"
#undef SERVICES
#undef RTOS
};
static int taskEntryOperand(const char *Kernel, const char *Symbol) {
#define ENTRY(ID, NAME, IDX) if (!strcmp(Kernel, #ID) && !strcmp(Symbol, #NAME)) return IDX;
#define WAIT(ID, NAME, IDX)
#define TIMEOUT(ID, NAME, IDX)
#include "catalog/operands.def"
#undef TIMEOUT
#undef WAIT
#undef ENTRY
  return -1;
}
static int waitOperand(const char *Kernel, const char *Symbol) {
#define ENTRY(ID, NAME, IDX)
#define WAIT(ID, NAME, IDX) if (!strcmp(Kernel, #ID) && !strcmp(Symbol, #NAME)) return IDX;
#define TIMEOUT(ID, NAME, IDX)
#include "catalog/operands.def"
#undef TIMEOUT
#undef WAIT
#undef ENTRY
  return -1;
}
static int timeoutOperand(const char *Kernel, const char *Symbol) {
#define ENTRY(ID, NAME, IDX)
#define WAIT(ID, NAME, IDX)
#define TIMEOUT(ID, NAME, IDX) if (!strcmp(Kernel, #ID) && !strcmp(Symbol, #NAME)) return IDX;
#include "catalog/operands.def"
#undef TIMEOUT
#undef WAIT
#undef ENTRY
  return -1;
}
struct Fact { const char *Kind, *Kernel, *First, *Text; int Bytes; };
static const Fact Facts[] = {
#define API(ID, NAME, PARAMS) {"API", #ID, #NAME, PARAMS, 0},
#define TYPE(ID, NAME, BYTES, CONDITION) {"TYPE", #ID, #NAME, CONDITION, BYTES},
#define LAYER(ID, KIND, PAIR) {"LAYER", #ID, #KIND, PAIR, 0},
#include "catalog/apis.def"
#undef LAYER
#undef TYPE
#undef API
};
int main() {
  for (const auto &P : Profiles) std::printf("RTOS %s %s %s %s\n", P.Name, P.Anchors[0], P.Anchors[1], P.Anchors[2]);
  for (const auto &G : Groups) std::printf("SERVICES %s %s %s\n", G.Kernel, G.Name, G.Symbols);
  const char *Ops[][2] = {
#define ENTRY(ID, NAME, IDX) {#ID, #NAME},
#define WAIT(ID, NAME, IDX) {#ID, #NAME},
#define TIMEOUT(ID, NAME, IDX) {#ID, #NAME},
#include "catalog/operands.def"
#undef TIMEOUT
#undef WAIT
#undef ENTRY
  };
  for (const auto &O : Ops) std::printf("OPERAND %s %s %d %d %d\n", O[0], O[1], taskEntryOperand(O[0], O[1]), waitOperand(O[0], O[1]), timeoutOperand(O[0], O[1]));
  for (const auto &F : Facts) std::printf("%s %s %s %d %s\n", F.Kind, F.Kernel, F.First, F.Bytes, F.Text);
}
'''


# The plugin includes services.def and operands.def as X-macros (Catalog.cpp,
# Detection.cpp); apis.def must expand the same way. The compiled tables equal Python's.
def test_cxx_includes_the_row_files(tmp_path):
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        pytest.skip("no C++ compiler on PATH")
    source = tmp_path / "catalog.cpp"
    source.write_text(CXX)
    include = Path(catalog.__file__).resolve().parent.parent
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Werror", "-I", str(include), str(source), "-o",
                    str(tmp_path / "catalog")], check=True, env={"PATH": "/usr/bin:/bin", "CCACHE_DISABLE": "1"})
    out = subprocess.run([str(tmp_path / "catalog")], check=True, capture_output=True, text=True).stdout.splitlines()
    rows = [catalog._ROW.fullmatch(line).groups() for line in text("services.def").splitlines()]
    expected = [f"RTOS {kernel} {first} {' '.join(rest.split(', '))}" for kind, kernel, first, rest in rows
                if kind == "RTOS"]
    expected += [f"SERVICES {kernel} {first} {rest[1:-1]}" for kind, kernel, first, rest in rows
                 if kind == "SERVICES"]
    for kind, kernel, symbol, index in operands():
        entry = catalog.entry_operand(kernel, symbol)
        wait = catalog.wait_operand(kernel, symbol)
        timeout = timeout_operand(kernel, symbol)
        expected.append(f"OPERAND {kernel} {symbol} {-1 if entry is None else entry} {-1 if wait is None else wait} "
                        f"{-1 if timeout is None else timeout}")
    for line in text("apis.def").splitlines():
        kind, kernel, first, rest = catalog._ROW.fullmatch(line).groups()
        if kind == "TYPE":
            size, condition = re.fullmatch(r'(\d+), "(.*)"', rest).groups()
            expected.append(f"TYPE {kernel} {first} {size} {condition}")
        else:
            expected.append(f"{kind} {kernel} {first} 0 {rest[1:-1]}")
    assert out == expected
