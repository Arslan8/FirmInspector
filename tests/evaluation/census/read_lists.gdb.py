"""Runs inside GDB, with a paused single-vCPU FreeRTOS Cortex-M guest."""
import collections
import json
import os

import gdb


def symbol(name, optional=False):
    sym = gdb.lookup_global_symbol(name) or gdb.lookup_static_symbol(name)
    if sym is None:
        if optional:
            return None
        raise ValueError("missing required scheduler symbol " + name)
    return sym.value()


def census():
    target_pc = int(gdb.parse_and_eval("&xPortStartScheduler")) & ~1
    gdb.Breakpoint("*" + hex(target_pc), temporary=True)
    gdb.execute("continue")
    pc = int(gdb.parse_and_eval("$pc")) & ~1
    if pc != target_pc:
        raise ValueError("scheduler entry not reached")

    count = int(symbol("uxCurrentNumberOfTasks"))
    if not 0 < count < 65536:
        raise ValueError("invalid kernel task count")
    ready = symbol("pxReadyTasksLists")
    low, high = ready.type.strip_typedefs().range()
    if low != 0 or not 0 <= high < 4096:
        raise ValueError("unsupported ready-list array")
    lists = [("ready", prio, ready[prio]) for prio in range(high + 1)]
    for name in ("xDelayedTaskList1", "xDelayedTaskList2", "xSuspendedTaskList", "xTasksWaitingTermination"):
        head = symbol(name, optional=name in ("xTasksWaitingTermination", "xSuspendedTaskList"))
        if head is not None:
            lists.append((name, None, head))
    if int(symbol("xPendingReadyList")["uxNumberOfItems"]) != 0:
        raise ValueError("pending transitions at the requested checkpoint")
    tasks = {}
    occupancy = collections.Counter()
    name_bytes = None
    tcb = gdb.lookup_type("TCB_t").pointer()
    for label, prio, head in lists:
        length = int(head["uxNumberOfItems"])
        if not 0 <= length <= count:
            raise ValueError("invalid list length")
        end = head["xListEnd"]
        sentinel = int(end.address)
        previous = sentinel
        pos = end["pxNext"]
        for _ in range(length):
            address = int(pos)
            if address == sentinel:
                raise ValueError("list ended before its declared length")
            node = pos.dereference()
            owner = int(node["pvOwner"])
            if (owner in tasks or int(node["pxPrevious"]) != previous
                    or int(node["pxContainer"]) != int(head.address)):
                raise ValueError("duplicate task, broken back link, or wrong container")
            task = node["pvOwner"].cast(tcb).dereference()
            if int(task["xStateListItem"].address) != address:
                raise ValueError("list member does not match its owner's state node")
            actual_priority = int(task["uxPriority"])
            if prio is not None and actual_priority != prio:
                raise ValueError("ready list disagrees with TCB priority")
            namebuf = task["pcTaskName"]
            if name_bytes is None:
                name_bytes = namebuf.type.sizeof
            if namebuf.type.sizeof != name_bytes:
                raise ValueError("inconsistent task name layout")
            raw = bytes(gdb.selected_inferior().read_memory(int(namebuf.address), namebuf.type.sizeof))
            name, nul, _ = raw.partition(b"\0")
            if not nul:
                raise ValueError("unterminated TCB name")
            tasks[owner] = dict(tcb=owner, name=name.decode("utf-8", "backslashreplace"),
                                current_priority=actual_priority, state_list=label)
            if label != "xTasksWaitingTermination":
                occupancy[label] += 1
            previous = address
            pos = node["pxNext"]
        if int(pos) != sentinel or int(end["pxPrevious"]) != previous:
            raise ValueError("list sentinel does not close the traversal")
    if len(tasks) != count:
        raise ValueError("unique validated TCBs disagree with uxCurrentNumberOfTasks")
    current = int(symbol("pxCurrentTCB"))
    if current not in tasks:
        raise ValueError("selected task is missing from state lists")
    return dict(complete=True, boundary_pc=pc, uxCurrentNumberOfTasks=count,
                selected_tcb=current, live_task_count=sum(occupancy.values()),
                tasks=sorted(tasks.values(), key=lambda r:r["tcb"]), task_name_bytes=name_bytes,
                pending_deletion=count-sum(occupancy.values()), live_by_state=dict(occupancy),
                semaphore_count=None)


try:
    outcome = census()
except (gdb.error, ValueError, RuntimeError) as exc:
    outcome = dict(complete=False, error=str(exc))
with open(os.environ["FIRMINSPECTOR_CENSUS_FILE"], "w") as stream:
    json.dump(outcome, stream)
