# FreeRTOS task census at scheduler start

Stock QEMU stops the single Cortex-M3 vCPU at entry to `xPortStartScheduler` on MPS2 AN385. At this point the upstream FreeRTOS kernel has created its idle and configured timer tasks. GDB inspects the paused state directly. This is a separate validation tool. FirmInspector receives only the linked executable and runs before the debugger. The debugger uses the matching DWARF types to traverse the lists.

The census walks all ready-priority lists, both delay lists, and any available suspended and pending-deletion lists. It checks every forward/back link, sentinel, declared length, item container, and TCB-owned state item. It verifies ready-list index against current task priority, ensures each owner is unique, checks the selected TCB, and compares the total against `uxCurrentNumberOfTasks`. A nonempty pending-ready list or failed consistency check makes the result incomplete. Pending-deletion entries are reported separately from live tasks. A complete census describes this single checkpoint. The debugger cannot enumerate all semaphores from the task lists.

## Reproduce

Use the upstream build procedure with Cortex-M3 MPS2 support, FirmInspector, distro `qemu-system-arm` and Python-enabled `gdb-multiarch`. Each ELF must retain the matching kernel variable and type information for the validating debugger. Static inference disables DWARF and retains the ordinary ELF symbol table. Every run starts in a separate emulator process. The GDB remote transport uses a temporary local Unix socket.

```sh
python tests/evaluation/census/run.py --corpus "$CORPUS" --jobs 6 --output freertos-census.json
python tests/evaluation/census/run.py --elf "$CORPUS/freertos-build/O0/integer/app.elf" --output integer-census.json
```

On 58 builds of 26 upstream FreeRTOS demos, 58 complete censuses enumerated a total of 293 live task instances. The number of statically recognized creation sites equalled the snapshot count for 50/58 images (86.2%). For MessageBufferDemo, the O0 binary had 14 linked sites and 10 live tasks at this boundary. The O0 StaticAllocation binary had five sites and three live tasks. The O0 floating-point demo had four application tasks at priority 2, a kernel idle task at 0, and a timer task at 5.

The static analyzer reported 192 complete name/priority pairs across these builds. The multiset intersection with the live census contained 176 instances (91.7% of complete predictions, 60.1% of the 293 live instances). The comparison accounts for kernel task-name truncation, duplicates, and the current TCB priority. In zero images did static inspection recover every live name and priority with the correct multiplicity. FreeRTOS constructs its idle-task name in a local character array. Direct calls can also pass a wrapper argument through to the priority, create tasks after the checkpoint, or execute repeatedly. The raw snapshot and individual static sites are in `tests/evaluation/results/freertos-census.json`.
