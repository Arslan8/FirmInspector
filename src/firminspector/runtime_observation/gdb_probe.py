"""GDB Python script run against a paused Cortex-M guest without a symbol file."""

import json
import os
import runpy

import gdb


def observe(config, emit):
    frames = runpy.run_path(config["frame_decoder"])
    inferior = gdb.selected_inferior()
    code, pair = config["code"], config["pair"]
    memory = frames["Memory"]
    state = dict(
        status="running",
        startup_candidates=[],
        observed_tasks=[],
        restore_boundaries=0,
        validated_restores=0,
        unverified_returns=0,
        unmatched_contexts=[],
    )
    initial = {}
    observed = {}
    unmatched = set()

    def read(address, size):
        return bytes(inferior.read_memory(address, size))

    def reg(name):
        return int(gdb.parse_and_eval("$" + name)) & 0xFFFFFFFF

    def word(address):
        return int.from_bytes(read(address, 4), "little")

    def captured():
        return memory([(addr, read(addr, end - addr)) for addr, end in config["ram"]])

    points = {pair["svc_return"]: 11, pair["pendsv_return"]: 14}
    for pc in points:
        gdb.Breakpoint("*" + hex(pc), internal=True)
    state["stage"] = "waiting_for_first_restore"
    emit(state)
    pending = None
    probe = None
    while True:
        gdb.execute("continue", to_string=True)
        pc = reg("pc")
        if pc not in points:
            if pending is None or pc != pending[1]["pc"]:
                raise ValueError("guest stopped outside the expected dispatch probes")
            owner, frame = pending
            if (
                not reg("xpsr") & 0x1FF
                and reg("sp") == frame["thread_sp"]
                and word(pair["current_tcb_slot"]) == owner
            ):
                state["validated_restores"] += 1
                if owner not in observed and owner not in unmatched:
                    task = initial.get(owner)
                    if (
                        task
                        and task["entry"] == pc
                        and task["initial_frame"] == frame["frame"]
                    ):
                        observed[owner] = dict(
                            task, first_dispatch=state["restore_boundaries"]
                        )
                        state["observed_tasks"] = list(observed.values())
                    else:
                        unmatched.add(owner)
                        state["unmatched_contexts"] = sorted(unmatched)
                probe.delete()
                probe = pending = None
                emit(state)
                if state["restore_boundaries"] == config["max_dispatches"]:
                    break
            continue
        # An interrupt can tail-chain from one exception to the next. Only a
        # later stop in Thread mode on the expected stack confirms dispatch.
        if probe is not None:
            probe.delete()
            probe = pending = None
            state["unverified_returns"] += 1
        if state["restore_boundaries"] == config["max_dispatches"]:
            break
        if reg("xpsr") & 0x1FF != points[pc] or reg("lr") != 0xFFFFFFFD:
            raise ValueError(
                "guest stopped outside the supported return to Thread mode on PSP"
            )
        owner = word(pair["current_tcb_slot"])
        if not any(start <= owner and owner + 4 <= end for start, end in config["ram"]):
            raise ValueError("selected context lies outside captured SRAM")
        sw_sp = word(owner)
        if not any(
            start <= sw_sp and sw_sp + 64 <= end for start, end in config["ram"]
        ):
            raise ValueError("selected saved stack lies outside captured SRAM")
        frame = frames["frame_at"](memory([(sw_sp, read(sw_sp, 64))]), sw_sp, code)
        if not frame:
            raise ValueError("invalid selected exception frame")
        if state["stage"] == "waiting_for_first_restore":
            if points[pc] != 11:
                raise ValueError("first observed return is not the startup SVC")
            initial = {
                t["tcb"]: t for t in frames["startup_tasks"](captured(), code, owner)
            }
            state["startup_candidates"] = list(initial.values())
            state["stage"] = "watching_restores"
        state["restore_boundaries"] += 1
        if frame["pc"] in points:
            raise ValueError("restored thread PC aliases a handler return breakpoint")
        probe = gdb.Breakpoint("*" + hex(frame["pc"]), internal=True)
        pending = owner, frame
        emit(state)
    state.update(status="completed_window", stage="dispatch_limit")
    emit(state)


cfg = json.load(open(os.environ["FIRMINSPECTOR_PROBE_CONFIG"]))
out = os.environ["FIRMINSPECTOR_PROBE_OUTPUT"]


def save(state):
    with open(out + ".new", "w") as stream:
        json.dump(state, stream)
    os.replace(out + ".new", out)


try:
    observe(cfg, save)
except Exception as error:
    previous = json.load(open(out)) if os.path.isfile(out) else {}
    previous.update(status="observation_error", detail=str(error))
    save(previous)
