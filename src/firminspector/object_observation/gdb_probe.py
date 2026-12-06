"""Run inside GDB. Emit immutable observations at entry and matched AAPCS returns."""
import json
import os

import gdb


def observe(config):
    inferior = gdb.selected_inferior()
    hooks = {int(k): v for k, v in config["hooks"].items()}
    svc = config["pair"]["svc_return"]
    try:
        ticks = gdb.lookup_type("TickType_t").sizeof
        tcbs = gdb.lookup_type("TCB_t").pointer()
    except gdb.error as error:
        return {"status": "unsupported", "detail": "missing kernel type information: " + str(error)}
    if ticks not in (2, 4):
        return {"status": "unsupported", "detail": "only 16-bit and 32-bit FreeRTOS ticks are supported"}

    # Accessing these fields up front distinguishes incompatible debug types.
    for name in ("pcTaskName", "uxPriority"):
        tcbs.target()[name]
    current_slot = int(gdb.parse_and_eval("&pxCurrentTCB"))
    if current_slot != config["pair"]["current_tcb_slot"]:
        raise ValueError("typed current TCB disagrees with the exception restore code")
    points = {}

    def breakpoint(pc):
        if pc not in points:
            points[pc] = gdb.Breakpoint("*" + hex(pc), internal=True)

    for pc, item in hooks.items():
        if item["api"] in ("xTaskGenericNotify", "xTaskGenericNotifyFromISR"):
            block = gdb.block_for_pc(pc)
            formals = [x.name for x in block if x.is_argument] if block and block.function else []
            if formals[:2] == ["xTaskToNotify", "uxIndexToNotify"]:
                item["notification_index_arg"] = 1
                item["words"] = max(item["words"], 2)
            elif formals[:2] == ["xTaskToNotify", "ulValue"]:
                item["notification_index"] = 0
    for pc in (*hooks, svc):
        breakpoint(pc)
    scheduled = False
    calls = 0
    pending = {}
    with open(config["trace"], "w", buffering=1) as trace:
        while calls < config["max_events"]:
            gdb.execute("continue", to_string=True)
            frame = gdb.selected_frame()

            def reg(name):
                return int(frame.read_register(name)) & 0xffffffff

            def word(address):
                return int.from_bytes(bytes(inferior.read_memory(address, 4)), "little")

            pc, sp, exception = reg("pc"), reg("sp"), reg("xpsr") & 0x1ff
            if pc == svc:
                if exception != 11:
                    raise ValueError("startup SVC return reached outside SVC mode")
                scheduled = True
                continue
            if exception:
                actor = {"kind": "exception", "number": exception}
                context = ("exception", exception)
            elif scheduled:
                tcb = word(current_slot)
                if not any(a <= tcb and tcb + tcbs.target().sizeof <= b for a, b in config["ram"]):
                    raise ValueError("current task control block outside known RAM")
                task = gdb.Value(tcb).cast(tcbs).dereference()
                task_name = task["pcTaskName"]
                octets = bytes(inferior.read_memory(int(task_name.address), task_name.type.sizeof))
                actor = {"kind": "task", "tcb": tcb, "name": octets.split(b"\0", 1)[0].decode("utf-8", "replace"),
                         "priority": int(task["uxPriority"])}
                context = ("task", tcb)
            else:
                actor = {"kind": "startup"}
                context = ("startup",)
            stack = pending.setdefault(context, [])
            # The same return PC can be pending in several tasks or IRQ contexts.
            # A tail-called wrapper can also share its caller's SP and return PC.
            while stack and stack[-1][1:] == (pc, sp):
                token = stack.pop()[0]
                print(json.dumps({"event": "return", "call": token, "r0": reg("r0")}), file=trace)
            if pc not in hooks:
                if pc not in points:
                    raise ValueError("guest stopped outside observation breakpoints")
                continue
            item = hooks[pc]
            calls += 1
            if item["api"] == "vTaskDelete":
                target = reg("r0") or actor.get("tcb")
                print(json.dumps({"event": "task_delete", "call": calls, "tcb": target, "actor": actor}), file=trace)
                pending.pop(("task", target), None)
                continue
            lr = reg("lr")
            if not lr & 1 or not any(a <= (lr & ~1) < b for a, b in config["code"]):
                raise ValueError("API entry has no executable Thumb return address")
            words = [reg("r" + str(i)) if i < 4 else word(sp + (i-4)*4) for i in range(item["words"])]
            idx = item.get("notification_index_arg")
            notification_index = words[idx] if idx is not None else item.get("notification_index")
            print(json.dumps(dict(event="entry", notification_index=notification_index, call=calls, api=item["api"], pc=pc, actor=actor,
                                  parent=stack[-1][0] if stack else None, lr=lr, words=words)), file=trace)
            stack.append((calls, lr & ~1, sp))
            breakpoint(lr & ~1)
    return {"status": "completed_window", "bounded_by": "api_entries", "tick_width_bits": ticks*8}


cfg = json.load(open(os.environ["FIRMINSPECTOR_PROBE_CONFIG"]))
try:
    result = observe(cfg)
except Exception as error:
    result = {"status": "observation_error", "detail": str(error)}
with open(os.environ["FIRMINSPECTOR_PROBE_OUTPUT"], "w") as out:
    json.dump(result, out)
