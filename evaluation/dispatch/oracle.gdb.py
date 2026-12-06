"""Independent unstripped truth: observe stack-initializer inputs/returns, then walk typed lists."""

import gdb
import json
import os
import runpy

entries = {}


def reg(name):
    return int(gdb.parse_and_eval("$" + name)) & 0xFFFFFFFF


class Returned(gdb.Breakpoint):
    def __init__(self, caller, task_pc):
        super().__init__("*" + hex(caller), temporary=True, internal=True)
        self.task_pc = task_pc

    def stop(self):
        entries[reg("r0")] = self.task_pc
        return False


class Constructor(gdb.Breakpoint):
    def stop(self):
        Returned(reg("lr") & ~1, reg("r1") & ~1)
        return False


Constructor(
    "*" + hex(int(gdb.parse_and_eval("&pxPortInitialiseStack")) & ~1), internal=True
)
# This independent walker checks every link and the declared kernel count
# against typed TCBs. The firmware sensor does not have access to those types.
runpy.run_path(os.environ["FIRMINSPECTOR_LIST_ORACLE"])
output = os.environ["FIRMINSPECTOR_CENSUS_FILE"]
truth = json.load(open(output))
if truth["complete"]:
    tp = gdb.lookup_type("TCB_t").pointer()
    for task in truth["tasks"]:
        top = int(gdb.Value(task["tcb"]).cast(tp).dereference()["pxTopOfStack"])
        task["entry"] = entries.get(top)
    truth["entry_observations"] = len(entries)
    if any(t["entry"] is None for t in truth["tasks"]):
        truth.update(
            complete=False,
            error="could not associate an initializer return with every live TCB",
        )
with open(output, "w") as f:
    json.dump(truth, f)
