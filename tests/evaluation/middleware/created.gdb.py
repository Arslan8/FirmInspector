"""Read ThreadX's own created-object registries at first scheduler dispatch."""
import json
import os
import gdb
target = int(gdb.parse_and_eval("&_tx_thread_schedule")) & ~1
gdb.Breakpoint("*" + hex(target), temporary=True)
gdb.execute("continue")
if int(gdb.parse_and_eval("$pc")) != target:
    raise ValueError("scheduler entry not reached")
rows, unavailable = {}, []
for kind, magic in (("thread", 0x54485244), ("semaphore", 0x53454D41), ("mutex", 0x4D555445),
                    ("queue", 0x51554555), ("event_flags", 0x4456444E), ("byte_pool", 0x42595445),
                    ("block_pool", 0x424C4F43), ("timer", 0x4154494D)):
    prefix = "_tx_" + kind
    key = "tx_event_flags_group" if kind == "event_flags" else "tx_" + kind
    if not gdb.lookup_global_symbol(prefix + "_created_count") and not gdb.lookup_global_symbol(prefix + "_created_ptr"):
        if kind in ("thread", "semaphore", "mutex"):
            raise ValueError("required ThreadX registry unavailable: " + kind)
        unavailable.append(kind)
        continue
    count = int(gdb.parse_and_eval(prefix + "_created_count"))
    head = gdb.parse_and_eval(prefix + "_created_ptr")
    if not 0 <= count < 16384 or (count == 0) != (int(head) == 0):
        raise ValueError("invalid " + key + " registry metadata")
    ptr = head
    known = {}
    for _ in range(count):
        obj = ptr.dereference()
        if int(ptr) in known or int(obj[key + "_id"]) != magic:
            raise ValueError("duplicate or invalid object")
        prev = obj[key + "_created_previous"]
        nxt = obj[key + "_created_next"]
        if (int(prev.dereference()[key + "_created_next"]) != int(ptr) or
                int(nxt.dereference()[key + "_created_previous"]) != int(ptr)):
            raise ValueError("registry backlink mismatch")
        namep = obj[key + "_name"]
        name = namep.string(errors="backslashreplace") if int(namep) else None
        known[int(ptr)] = {"name": name, "address": int(ptr)}
        if kind == "thread":
            known[int(ptr)]["priority"] = int(obj[key + "_priority"])
        ptr = nxt
    if int(head) != int(ptr):
        raise ValueError("registry size does not match cycle")
    rows[kind] = list(known.values())
with open(os.environ["FIRMINSPECTOR_CENSUS_FILE"], "w") as stream:
    json.dump(dict(complete=True, boundary_pc=target, registries=rows, unavailable=unavailable), stream)
