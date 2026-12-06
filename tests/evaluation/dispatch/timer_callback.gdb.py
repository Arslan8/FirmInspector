"""Independent control: stop inside an application timer callback and identify its running TCB."""

import gdb
import json
import os


names = ("prvAutoReloadTimerCallback", "prvOneShotTimerCallback")
addresses = {int(gdb.parse_and_eval("&" + n)) & ~1: n for n in names}
for address in addresses:
    gdb.Breakpoint("*" + hex(address), internal=True)
gdb.execute("continue")
pc = int(gdb.parse_and_eval("$pc"))
control = gdb.parse_and_eval("pxCurrentTCB")
name = control.dereference()["pcTaskName"]
result = dict(
    complete=pc in addresses,
    callback=addresses.get(pc),
    callback_pc=pc,
    tcb=int(control),
    running_task_name=name.string(errors="replace"),
)
with open(os.environ["FIRMINSPECTOR_CENSUS_FILE"], "w") as f:
    json.dump(result, f)
