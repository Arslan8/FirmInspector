# Observe task entries on a running Cortex-M3

The optional `observe-tasks` command boots a linked FreeRTOS ELF on stock QEMU's MPS2 AN385 model. It uses no DWARF, firmware symbol names, known creation PCs or known scheduler addresses. The firmware must actually run on this board. The static command works separately.

```sh
firminspector observe-tasks stripped.elf --max-dispatches 64 --timeout 6 -o tasks.json
```

Install `qemu-system-arm` and a Python-enabled `gdb-multiarch`. The monitor uses a private Unix socket and launches one vCPU. Use `--qemu` and `--gdb` to select their executable paths. FirmInspector takes a private copy of the input, hashes that copy, and supplies the same bytes to QEMU. GDB receives no executable or symbol file. Executable sections must be loaded at the addresses used for their static analysis. The SRAM capture covers the union of the supported writable ELF spans.

## What the counts measure

1. The vector table supplies the SVC and PendSV handler entries. Capstone checks the paired save/restore sequences, including a lookup through the same current-TCB slot, an R4–R11 save and reload, PSP selection and exception return. Only the integer Cortex-M3 port is enabled for execution. A static recognizer also knows the corresponding floating-point port pattern.
2. At the first startup exception return, QEMU is paused. The monitor searches linked SRAM for a **stored code address in the PC slot of an initial thread stack frame**. It checks the synthetic xPSR and return address, finds the TCB that owns the saved stack, verifies its two owned list items and follows the state-list links. The first selected task supplies the reference ready-list array and task-return trampoline. Compatible blocked/suspended startup objects must individually pass the other-list and initial event-key checks. This is a single snapshot of the initialization result; the monitor does not log every instruction or every pointer store.
3. For each return in the observation window, the monitor reads the selected control block and saved PC, then breaks at the target. The PC, current TCB, actual Thread mode, and unstacked SP must all agree. Intervening/tail-chained interrupts are handled explicitly. `observed_tasks` only credits a startup entry when the confirmed PC and frame match its prepared record. A timer callback running within the same context is not another task. Separate TCBs can own the same entry.
4. `startup_candidates` gives the profiles prepared by first SVC. Each record has a control block, entry, stack-frame address, initial priority and name when decodable. `observed_tasks` is the executed subset. Later selected contexts without established startup entry are separately recorded under `unmatched_contexts`. No assumption about a lifetime task total follows from this window. Firmware can later create, delete or reprioritize tasks, and TCB storage can be reused. The v1 observer does not disambiguate those later lifetimes.

The capture is specialized to the GCC integer FreeRTOS context switch, Cortex-M3, 16/32-bit ticks, the checked no-MPU TCB/list layouts, and writable ELF load spans inside MPS2 SRAM. Different ports or absent structural evidence can give an unsupported result or leave startup entries unknown. Long or non-ASCII task names may be unavailable. Software that stays indefinitely on one CPU context may never reach the configured restore count. `partial_timeout` preserves previously collected evidence and records the missed observation budget. Scheduling between returns can vary under debugger instrumentation.

## Evaluation

The observer inspected GNU strip-all images in their own emulator processes. A separate stock QEMU run received each original ELF. Its debugger captured the actual task-entry argument at `pxPortInitialiseStack`, matched each initializer **return value** to the typed TCB's saved-stack pointer, independently walked the kernel's task lists and checked the declared task count at port startup. A correct tuple requires the same TCB address, entry PC, priority and name. The two debuggers share no memory or observations.

| Cohort | Images | Oracle startup tasks | Correct prepared task tuples | Correct entries executed in window | Extra prepared / executed | Windows reaching 64 restores |
|---|---:|---:|---:|---:|---:|---:|
| Primary FreeRTOS builds, including configuration variants | 58 | 293 | 293 | 278 | 0 / 0 | 43 |
| Four historical version-holdout tags on the same port | 32 | 176 | 176 | 168 | 0 / 0 | 24 |
| Four newly built kernel tags (V10.2.1, V10.4.3, V10.6.1, V11.3.0) | 32 | 176 | 176 | 168 | 0 / 0 | 24 |

Each experiment used 64 restore boundaries or six seconds of wall time. The remaining 31 windows returned partial-timeout reports. Every startup census was captured and independently checked. The measured 614/645 actual entries are a lower bound for these specific windows; IRQ timing and timeouts can change this count when reproduced. The primary and two version cohorts contained respectively 48, 56 and 56 more task instances than distinct entry functions, counted per image. Field releases for unrelated boards are outside this dynamic evaluation. The static analysis retains its own scope and scores.

A named TimerDemo control also ran until an application timer callback executed. The debugger saw `prvAutoReloadTimerCallback` at PC 0x60c in task `Tmr Svc`. The corresponding stripped observer recognized the owner task and reported no task at PC 0x60c. The floating-point application test exercises software arithmetic on the integer Cortex-M3 port.

Build the [primary cohort](../reproduce.md) and the [kernel-version holdout](../versions/README.md). Run from the FirmInspector project root after installing the package.

```sh
python tests/evaluation/dispatch/evaluate.py "$WORK" --jobs 6 --max-dispatches 64 --timeout 6 \
    --output results.json.gz
python tests/evaluation/dispatch/evaluate.py "$WORK/holdout" --manifest manifest.json --jobs 6 \
    --max-dispatches 64 --timeout 6 --output version-results.json.gz
python tests/evaluation/versions/build.py "$WORK/new-tags" "$FREERTOS" "$FASTDYN" --accuracy-holdout
python tests/evaluation/dispatch/evaluate.py "$WORK/new-tags" --manifest manifest.json --jobs 6 \
    --max-dispatches 64 --timeout 6 --output new-tag-results.json.gz
```

The [primary results](results.json.gz) and [historical kernel-version results](version-results.json.gz) and [new kernel-version results](new-tag-results.json.gz) include input hashes, emulator/debugger revisions, exact debugger census rows, task-entry observations, partial statuses and window counts. The primary file includes the executed callback control.
