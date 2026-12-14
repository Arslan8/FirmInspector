# Kernel catalog

`src/firminspector/linked/catalog` holds three row files. The docstring of [`firminspector.linked.catalog`](../../src/firminspector/linked/catalog/__init__.py) specifies their format.

- `services.def`: the three anchors that identify each kernel, and its services by subsystem.
- `operands.def`: the C parameter index of each task creator's entry function (`ENTRY`) and of each timeout that never blocks when it is zero (`WAIT`).
- `apis.def`: parameter lists (`API`), the default widths of configurable types (`TYPE`), and wrapper layers (`LAYER`). The evidence for every row is in [apis-evidence.md](apis-evidence.md).

The LLVM plugin includes `services.def` and `operands.def` as X-macros. `apis.def` follows the same format, so the preprocessor can include it as well.

The rows of ThreadX, Zephyr, RT-Thread, NuttX, RTX5 and ChibiOS were checked against each kernel's source tree, at the versions listed in the evidence document, and against linked vehicle builds. The FreeRTOS rows did not change.

## Subsystem names

Subsystem names are labels for reports. No analysis in FirmInspector or FirmBOLT branches on them. Each kernel uses the core names `thread`, `scheduler`, `semaphore`, `mutex`, `queue`, `event`, `timer` and `memory`. A kernel group that fits one of these is filed under it. Groups that fit none keep a kernel-specific name.

| kernel | filed under a core name | kernel-specific groups |
| --- | --- | --- |
| threadx | byte and block pools → memory | trace |
| zephyr | message queue, k_queue, stack, pipe, mailbox → queue; work queue, watchdog → timer; memory slab, heap → memory | condvar, poll, futex, userspace, fatal |
| rtthread | mailbox, message queue, pipe → queue; work queue → timer; memory pool, heap → memory | critical, condvar, signal, completion, waitqueue |
| nuttx | task → thread; pipe → queue; clock and the sleep calls (usleep, sleep, nanosleep, clock_nanosleep, nxsig_usleep, nxsig_sleep, nxsig_nanosleep) → scheduler; work queue, watchdog → timer; heap, mempool → memory | rwlock, spinlock, condvar, barrier, signal, io, irq, net |
| rtx5 | osDelay, osDelayUntil → scheduler; watchdog → timer; memory pool → memory | kernel, thread_flags, safety |
| chibios | mailbox, pipe → queue; memory pools, heap, core allocator → memory | condvar, message, system, registry, delegate, cache, factory, measurement, fault, trace |

RTX5's `svcRtx*` and `isrRtx*` functions are services in the same row as the `os*` function that reaches them.

## Changes from the previous rows

**Anchors.** Four kernels have new anchors. The old anchors failed on real images:

| kernel | old | new | why |
| --- | --- | --- | --- |
| threadx | `_tx_thread_create`, `_tx_thread_system_resume`, `_tx_thread_system_suspend` | `_tx_thread_shell_entry`, `_tx_thread_timeout`, `_tx_timer_expiration_process` | Under TX_NOT_INTERRUPTABLE, the kernel calls `_tx_thread_system_ni_resume` and `_tx_thread_system_ni_suspend` instead, so `--gc-sections` drops the old anchors, and GCC LTO renames or inlines `_tx_thread_create`. |
| zephyr | `z_ready_thread`, `z_reschedule`, `z_impl_k_sem_take` | `z_prep_c`, `z_thread_entry`, `z_impl_k_thread_abort` | `--gc-sections` removes `z_impl_k_sem_take` from applications that take no semaphore. The old triple failed on 10 of 21 images, including all three F429 board images. |
| rtthread | `rt_thread_startup`, `rt_thread_init`, `rt_schedule` | `rt_schedule`, `rt_object_init`, `rt_object_detach` | 9 of 24 GCC 13.3 F429 builds (all LTO) keep `rt_thread_startup` only as `rt_thread_startup.isra.0`, and inline or rename `rt_thread_init`. |
| rtx5 | `osKernelInitialize`, `osRtxThreadDispatch`, `osRtxThreadReadyPut` | `osRtxTick_Handler`, `osRtxPendSV_Handler`, `osRtxThreadDispatch` | Optimizing LTO inlines `osKernelInitialize`, and usually `osRtxThreadReadyPut`, so detection failed on 10 of 10 such builds. The CMSIS-RTOS2 wrappers of FreeRTOS, ThreadX and Zephyr also define `osKernelInitialize`. |

**Services removed.** `nxsched_yield` does not exist in NuttX 12.8.0. Zephyr's `k_yield` is a static inline `__syscall` wrapper that has no symbol in optimized images. `LAYER(zephyr, call, "k_% z_impl_k_%")` now describes it, and `z_impl_k_yield` remains a service. No other existing service was removed.

**Services added.** Every service in the verified rows is included, except the task creators (see below). Among them are NuttX `nxsem_wait`, the ThreadX error-checking `_txe_*` layer, and the RTX5 `svcRtx*`/`isrRtx*` functions.

**Task creators are not services.** A function with an `ENTRY` row is not listed in `SERVICES` for any kernel. This keeps the convention of FreeRTOS, ThreadX and ChibiOS. The verified NuttX, Zephyr, RT-Thread and RTX5 rows listed their creators as services, and 19 symbols are left out for that reason (for example `osThreadNew`, `rt_thread_init`, `task_create`, `z_setup_new_thread`). Task discovery uses `ENTRY` rows alone, in FirmInspector and in the LLVM plugin, so leaving them out loses no task. As services, they would become candidates for FirmBOLT's constant-argument versions. The plugin finds task entries by the creator's exact name, and those versions are renamed `<name>.<kernel>`. Creators can join `SERVICES` once both FirmBOLT planners skip `ENTRY` symbols. Their `API` rows remain.

**Operands added.** The verified `WAIT` and `ENTRY` rows of each kernel are included, along with `ENTRY(rtx5, svcRtxThreadNew, 0)` and thirteen RTX5 `WAIT` rows for `svcRtx*`/`isrRtx*` functions. Each `svcRtx*` function waits only when its timeout is nonzero (for example `Source/rtx_semaphore.c:383`, and `svcRtxDelay` returns at `ticks == 0`, `Source/rtx_delay.c:36`). Each `isrRtx*` function rejects a nonzero timeout (`Source/rtx_semaphore.c:524`). The tests check every `WAIT` and `ENTRY` index against the symbol's `API` row.

## Wait operand positions

Without DWARF, a wait operand's AAPCS position used to be taken as word = C index, 4 bytes, for every kernel except FreeRTOS, Zephyr and NuttX. That position is wrong for ChibiOS when `CH_CFG_INTERVALS_SIZE` is 64: the timeout is a `sysinterval_t` in r2:r3, so `chSemWaitTimeout(&sem, TIME_INFINITE)` would read r1 = 0 and report `no_wait`. The no-DWARF position now comes from the service's `API` row. It is used only when every parameter up to and including the wait operand is `p` or `w`. A `TYPE`-sized operand such as ChibiOS's `sysinterval_t` has no position without DWARF. This changes only ChibiOS's fifteen `WAIT` rows. Every ThreadX, RT-Thread and RTX5 row keeps its old position, and a service with no `API` row keeps the old default.

With DWARF, a parameter whose typedef is a `TYPE` row of its kernel is placed like its single member. Before, only Zephyr's wait operand was unwrapped. Now, for example, `duration` and `period` of `z_impl_k_timer_start` also get positions; previously the walk stopped at `duration`. Wait classifications do not change, because every Zephyr wait operand was already unwrapped.

## Open questions

These remain open. Each one needs a decision or a capability beyond this catalog:

- **Preemption on wake.** On a successful send or receive, the queue and mailbox `WAIT` rows of every kernel can wake a higher-priority thread, which then preempts the caller inside the call, even with a zero timeout. The caller never suspends. The FreeRTOS `xQueueGenericSend` and `xQueueReceive` rows already accept this, so the new rows follow them. If "never yields" is meant to exclude in-call preemption, every kernel's rows must be revisited together.
- **Zephyr `K_THREAD_DEFINE`.** Static threads are records in `_static_thread_data`. No `ENTRY` row can find them, and reading data sections needs new FirmInspector support.
- **LTO and inlined services.** On optimizing LTO images, many public services (Zephyr `z_impl_*`, RTX5 `os*`) are inlined and lose their symbols. The kernel is still detected, but symbol-based service matching finds few sites. GCC can also specialize a body to the timeouts its callers pass (ChibiOS `chMBFetchTimeoutS` in an F429 LTO image has no zero test). A rewrite must never add a new zero-timeout call to such a body.
- **ThreadX `TX_NO_TIMER`.** It compiles out the anchor `_tx_timer_expiration_process`. No shipped configuration enables it, and `TX_SAFETY_CRITICAL` forbids it. If such builds matter, `_tx_thread_create` could serve as the third anchor, at the cost of GCC LTO images.
- **ChibiOS anchors.** The existing anchors match none of 28 minimal `--gc-sections` builds. `chSysInit`, `chSchGoSleepS`, `chThdExit` would match them, but adopting them widens the set of images that FirmBOLT treats under the referenced-indirect-targets contract. That is a user decision.
- **Assembly services.** RT-Thread's `rt_hw_interrupt_disable` and `rt_hw_interrupt_enable` are size-0 assembly symbols, and RTX5's `osFaultResume` is assembled only with `RTX_SAFETY_FEATURES`. FirmInspector's ELF side cannot match them; only IR call names can. They stay because they are documented API.
- **NuttX and ChibiOS wait sites without constants.** On the vehicle images, every NuttX and ChibiOS `WAIT` site still comes out `unknown`, even `mov.w r1, #-1; bl chSemWaitTimeout`, because `call_arguments` recovers no word constants there. That is a separate caller-facts issue.
- **NuttX evaluation.** `tests/evaluation/nuttx` was measured with the previous two NuttX rows and should be rerun.

These are settled:

- **Subsystem vocabulary.** The core names above replace the kernel-specific names that the verified rows used for the same groups.
- **Thread creators as services.** Every kernel now keeps them as `ENTRY` only, as described above.
- **ChibiOS without DWARF.** Settled by the `API`-row positions described above.
- **Old anchors in FirmBOLT fixtures.** FirmBOLT updates these in the same change that moves its FirmInspector pin.
- **RT-Thread `_prio` waits.** Their timeout is C index 4, which is `[sp+0]` in both the `API` row and DWARF. Without DWARF, that slot is read only when stack arguments are enabled.
