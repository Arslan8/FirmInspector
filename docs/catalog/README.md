# Kernel catalog

`src/firminspector/linked/catalog` holds three row files. The docstring of [`firminspector.linked.catalog`](../../src/firminspector/linked/catalog/__init__.py) specifies their format.

- `services.def`: the three anchors that identify each kernel, and its services by subsystem.
- `operands.def`: the C parameter index of each task creator's entry function (`ENTRY`), of each timeout that never blocks when it is zero (`WAIT`), and of each other timeout of a blocking service (`TIMEOUT`).
- `apis.def`: parameter lists (`API`), the default widths of configurable types (`TYPE`), and wrapper and callee layers (`LAYER`, with `inward` for callees that are never followed outward). The evidence for every row is in [apis-evidence.md](apis-evidence.md).

[not-services.md](not-services.md) lists every kernel call the test vehicles make that is not catalogued, with the reason.

The LLVM plugin includes `services.def` and `operands.def` as X-macros (with `ENTRY`, `WAIT` and `TIMEOUT` defined for the latter). `apis.def` follows the same format, so the preprocessor can include it as well.

The rows of ThreadX, Zephyr, RT-Thread, NuttX, RTX5 and ChibiOS were checked against each kernel's source tree, at the versions listed in the evidence document, and against linked vehicle builds. The FreeRTOS rows did not change.

## Subsystem names

Subsystem names are labels for reports. No analysis in FirmInspector or FirmBOLT branches on them. Each kernel uses the core names `thread`, `scheduler`, `semaphore`, `mutex`, `queue`, `event`, `timer` and `memory`. A kernel group that fits one of these is filed under it. Groups that fit none keep a kernel-specific name.

| kernel | filed under a core name | kernel-specific groups |
| --- | --- | --- |
| threadx | byte and block pools → memory | trace |
| zephyr | message queue, k_queue, stack, pipe, mailbox → queue; work queue, watchdog → timer; memory slab, heap → memory | condvar, poll, futex, userspace, fatal |
| rtthread | mailbox, message queue, pipe, data queue → queue; work queue → timer; memory pool, heap, memheap, small-mem, slab → memory | critical, condvar, signal, completion, waitqueue, object |
| nuttx | task → thread; pipe → queue; clock and the sleep calls (usleep, sleep, nanosleep, clock_nanosleep, nxsig_usleep, nxsig_sleep, nxsig_nanosleep) → scheduler; work queue, watchdog → timer; heap, mempool → memory | rwlock, spinlock, condvar, barrier, signal, io, irq, net |
| rtx5 | osDelay, osDelayUntil → scheduler; watchdog → timer; memory pool → memory | kernel, thread_flags, safety |
| chibios | mailbox, pipe, objects FIFO, jobs queue → queue; binary semaphore → semaphore; virtual timers and time stamps → timer; memory pools, heap, core allocator → memory | condvar, message, system, registry, delegate, cache, factory, measurement, fault, trace |

RTX5's `svcRtx*` and `isrRtx*` functions are services in the same row as the `os*` function that reaches them. Hook installers (RT-Thread `rt_*_sethook`) are filed with the subsystem they hook; RT-Thread's object container (`rt_object_*`) has its own `object` group.

## What is a service

A service is a public function of the kernel, or of the OS library that NuttX ships with it, that acts on kernel state: threads, scheduling and time, synchronization objects, queues, events, timers, memory pools and heaps. Getters, initializers, hook installers and delete functions count, as in the verified rows. Every kernel call that a test vehicle makes (`services_called` in `/data/rtos-build/research/vehicles.json`) is a service, an `ENTRY` creator, or listed in [not-services.md](not-services.md) under one of these reasons:

- **macro** or **inline**: no function exists, or it never has a symbol, even at -O0. The services it expands to are catalogued.
- **callback**: running application code is part of the call's job. The code is passed to it (`chEvtDispatch`, `k_thread_foreach`, `pthread_once`), or registered for it to run (`exit` runs atexit functions, cleanup handlers and key destructors; `pthread_exit` and `pthread_cancel` run cleanup handlers; the delegate and job dispatchers run posted functions; the object cache calls its read and write functions on every miss). A service call is not a walk edge, so listing these would hide that code and still let a task report `complete_call_walk`. This is the verified rule for `chEvtDispatch`, applied to every kernel.
- **helper**: it touches only its arguments or memory the caller owns: attribute objects (`pthread_attr_*`, `posix_spawnattr_*`), signal sets, ChibiOS time arithmetic, Zephyr atomics, RT-Thread ring buffers, or an address computation. The walk sees its whole body.
- **driver**: NuttX file operations and RT-Thread `rt_device_*` dispatch through a driver's operation table.
- **internal**, **anchor**, **hook** and **entry**: kernel-internal or port assembly; an RTOS anchor kept out so that versioning cannot remove it; an application function the kernel calls; and Zephyr's `k_thread_user_mode_enter`.

A notification hook that a service calls only when the application has set one does not exclude the service: ThreadX `*_notify` callbacks (`tx_semaphore_put.c:133`, `tx_queue_send.c:177`, `tx_event_flags_set.c:608`), RT-Thread's data-queue `evt_notify` (`dataqueue.c:197-199`) and object hooks, and Zephyr timer stop functions (`timer.c:209-210`). These services exist to give, send, set or stop; the hook observes that, is usually unset, and can be compiled out (`TX_DISABLE_NOTIFY_CALLBACKS`). FirmInspector marks a call to such a service incomplete when the image registers the hook (see "Notification hooks" below). Signal handlers and cancellation cleanup that run at a cancellation point do not exclude a service either, or every NuttX blocking call would be excluded; that remains an open question below.

## Notification hooks

A hook that a service runs when the application has set one is no edge of a task's call walk. FirmInspector (`linked/workload/hooks.py`) therefore marks a service call incomplete when its service reaches a hook site by direct calls and the image registers that hook. The call's report row then has `"effect": "incomplete"` and `"hooks"`, its caller counts as incomplete, and no task walk through it reports `complete_call_walk`. The services stay in `SERVICES`.

| Kernel | Hook sites | Registered when |
| --- | --- | --- |
| ThreadX | `_tx_semaphore_put`, `_tx_semaphore_ceiling_put` | `_tx_semaphore_put_notify` or `_txe_semaphore_put_notify` may be called with a callback (word 1) not proven null |
| ThreadX | `_tx_queue_send`, `_tx_queue_front_send` | the same for `_tx_queue_send_notify` / `_txe_queue_send_notify` |
| ThreadX | `_tx_event_flags_set` | the same for `_tx_event_flags_set_notify` / `_txe_event_flags_set_notify` |
| ThreadX | `_tx_thread_terminate` | the same for `_tx_thread_entry_exit_notify` / `_txe_thread_entry_exit_notify` |
| RT-Thread | `rt_data_queue_push`, `rt_data_queue_pop` | `rt_data_queue_init` may be called with `evt_notify` (word 3) not proven null |
| RT-Thread | every function that loads a hook word `rt_<name>_hook` (`RT_OBJECT_HOOK_CALL` and the scheduler, memory, timer, interrupt, assert and exception hooks) | `rt_<name>_sethook` may be called with a hook (word 0) not proven null, a function other than that setter may store a value not proven null to the word (an inlined setter under LTO, or `rt_assert_set_hook` and `rt_hw_exception_install`), or the word's initial value is not null |
| Zephyr | `z_impl_k_timer_stop` (`timer.c:209-210`) | `k_timer_init` may be called with a `stop_fn` (word 2) not proven null, or a `K_TIMER_DEFINE` timer (the `_k_timer_list` area) starts with a non-null `stop_fn`; without a DWARF layout of `struct k_timer`, any such timer counts |

The `_txe_` and other outer layers inherit the hook through the direct call to the site. A setter "may be called" when the image transfers to it directly; without the `referenced_indirect_targets` contract, any linked setter may also be called through a computed address, so linking it registers the hook. Under the contract it is called indirectly only if a word in the loaded image or a `MOVW`/`MOV` immediate names it. A function loads a hook word when an address it materializes (a literal, or a `MOVW`/`MOVT` pair on one register, as Clang emits for v7-M) and an immediate offset it uses (a load or store offset, or an `ADD`/`SUB` immediate) together give the word, so a GCC `-O2` section anchor and Clang's merged globals count. A function stores to a hook word when a store may write any byte of it (`STR`, `STRB`/`STRH`, both words of `STRD`, every word of `STM`/`STMDB`) through a base register that may hold such an address, plus the store's offset or a known register index. A flow-sensitive analysis gives the constant addresses each register may hold: literals, `MOVW`/`MOVT`, copies, `ADD`/`SUB` immediates, and a base moved by an immediate writeback or an `LDM`/`STM`; callee-saved registers keep theirs across a call, and a join keeps every path's. A store whose value is proven null registers nothing. Both may find more than the code has. They find every access that reaches the word through its own address or a base plus constant offsets, but not an address loaded from memory or passed in a register. A store through a value the analysis does not follow is assumed to stay inside the C object it started from: an unknown index, other arithmetic on an address, and a pointer with more than 16 possible values near the hook words (a loop that walks an array; at a join it also hides the other path's values). Each hook word is a scalar of its own, and the start-up copy and clear loops write the initial value the rule reads. ThreadX, the data queue and Zephyr timers keep the callback in the object, which the rule assumes the application sets only through the setter or a static initializer (it does not write the control block itself); RT-Thread's hook words are static to the kernel. On the vehicles, with `-O4`'s contracts: ThreadX `-O0` and `-O2` mark 54 calls each (`-O0-noerrcheck` 48); RT-Thread `-O0` 1217, `-O2` 1064 and the Clang LTO build all 449; Zephyr `-O0` and `-O2` 3 each.

**Static inline API.** The verified rows left out ChibiOS's static inline API (`chBSem*`, `chFifo*`, `chJob*`, `chVTSet*`, and more) because it has no global symbol. At -O0 each one is a local function, and a walk that enters it sees the inner service only with arguments loaded from its own parameters. `chBSemWaitTimeout(&s, TIME_IMMEDIATE)` was therefore `unknown` instead of `no_wait`. These functions, and the Zephyr and RT-Thread header-inline functions the vehicles call, are now services. FirmInspector's `function_symbol` matches a local function only when exactly one definition has the name, so where several translation units keep a copy, the walk enters it as before. At -O2 they are inlined and change nothing.

## Changes from the previous rows

**Anchors.** Four kernels have new anchors. The old anchors failed on real images:

| kernel | old | new | why |
| --- | --- | --- | --- |
| threadx | `_tx_thread_create`, `_tx_thread_system_resume`, `_tx_thread_system_suspend` | `_tx_thread_shell_entry`, `_tx_thread_timeout`, `_tx_timer_expiration_process` | Under TX_NOT_INTERRUPTABLE, the kernel calls `_tx_thread_system_ni_resume` and `_tx_thread_system_ni_suspend` instead, so `--gc-sections` drops the old anchors, and GCC LTO renames or inlines `_tx_thread_create`. |
| zephyr | `z_ready_thread`, `z_reschedule`, `z_impl_k_sem_take` | `z_prep_c`, `z_thread_entry`, `z_impl_k_thread_abort` | `--gc-sections` removes `z_impl_k_sem_take` from applications that take no semaphore. The old triple failed on 10 of 21 images, including all three F429 board images. |
| rtthread | `rt_thread_startup`, `rt_thread_init`, `rt_schedule` | `rt_schedule`, `rt_object_init`, `rt_object_detach` | 9 of 24 GCC 13.3 F429 builds (all LTO) keep `rt_thread_startup` only as `rt_thread_startup.isra.0`, and inline or rename `rt_thread_init`. |
| rtx5 | `osKernelInitialize`, `osRtxThreadDispatch`, `osRtxThreadReadyPut` | `osRtxTick_Handler`, `osRtxPendSV_Handler`, `osRtxThreadDispatch` | Optimizing LTO inlines `osKernelInitialize`, and usually `osRtxThreadReadyPut`, so detection failed on 10 of 10 such builds. The CMSIS-RTOS2 wrappers of FreeRTOS, ThreadX and Zephyr also define `osKernelInitialize`. |

**Services removed.** `nxsched_yield` does not exist in NuttX 12.8.0. Zephyr's `k_yield` is a static inline `__syscall` wrapper that has no symbol in optimized images. `LAYER(zephyr, call, "k_% z_impl_k_%")` now describes it, and `z_impl_k_yield` remains a service. No other service of the previous rows was removed. Of the verified rows, NuttX `pthread_once`, `exit`, `pthread_exit` and `pthread_cancel` are left out by the callback rule above.

**Services added.** Every service in the verified rows is included, except the task creators (see below) and the four NuttX callback functions. Among them are NuttX `nxsem_wait`, the ThreadX error-checking `_txe_*` layer, and the RTX5 `svcRtx*`/`isrRtx*` functions. The vehicles' remaining kernel calls were then reviewed one by one: 29 NuttX, 19 Zephyr, 56 RT-Thread and 134 ChibiOS functions joined `SERVICES`, and 176 names are listed in [not-services.md](not-services.md).

**Task creators are not services.** A function with an `ENTRY` row is not listed in `SERVICES` for any kernel. This keeps the convention of FreeRTOS, ThreadX and ChibiOS. The verified NuttX, Zephyr, RT-Thread and RTX5 rows listed their creators as services, and 19 symbols are left out for that reason (for example `osThreadNew`, `rt_thread_init`, `task_create`, `z_setup_new_thread`). Task discovery uses `ENTRY` rows alone, in FirmInspector and in the LLVM plugin, so leaving them out loses no task. As services, they would become candidates for FirmBOLT's constant-argument versions. The plugin finds task entries by the creator's exact name, and those versions are renamed `<name>.<kernel>`. Creators can join `SERVICES` once both FirmBOLT planners skip `ENTRY` symbols. Their `API` rows remain.

**Operands added.** The verified `WAIT` and `ENTRY` rows of each kernel are included, along with `ENTRY(rtx5, svcRtxThreadNew, 0)`, thirteen RTX5 `WAIT` rows for `svcRtx*`/`isrRtx*` functions, and eight ChibiOS `WAIT` rows for the inline timeout wrappers `chBSemWaitTimeout(S)` (1), `chFifoTakeObjectTimeout(S)` (1), `chFifoReceiveObjectTimeout(S)` (2) and `chJobGetTimeout(S)` (1). Each passes its timeout unchanged to a service with a `WAIT` row at the same index (`chbsem.h:214`, `chobjfifos.h:216`, `:423`, `chjobs.h:217`), and the tests check that index agreement for every forwarding layer. Each `svcRtx*` function waits only when its timeout is nonzero (for example `Source/rtx_semaphore.c:383`, and `svcRtxDelay` returns at `ticks == 0`, `Source/rtx_delay.c:36`). Each `isrRtx*` function rejects a nonzero timeout (`Source/rtx_semaphore.c:524`). The tests check every `WAIT` and `ENTRY` index against the symbol's `API` row.

## Catalog train 3

**Inward layers.** `LAYER(kernel, inward, "outer inner")` is a call that consumers follow only from `outer` to its callee `inner`, never outward. It carries the ChibiOS mailbox, pipe, condition-variable and message waits into `chThdEnqueueTimeoutS`, `chThdSuspendTimeoutS` and `chSchGoSleepTimeoutS`, and the Zephyr `k_work_schedule`, `k_work_reschedule` and `k_work_poll_submit` into their `_for_queue`/`_to_queue` forms. A `call` row could not hold these pairs: the `inner` functions are services that rules start from, so an outward walk would make the outer function a wrapper that passes the timeout at the wrong position. The six RT-Thread rows `rt_mb_send* -> rt_mb_send_wait*` and `rt_mq_send* -> rt_mq_send_wait*` are now `inward` too: the wrappers take no timeout and pass 0 themselves, so a rule that binds the timeout of the `_wait` form must not match their callers by C parameter (the plugin refused those calls with `signature-mismatch`). See the docstring of [`firminspector.linked.catalog`](../../src/firminspector/linked/catalog/__init__.py) and the method section of [apis-evidence.md](apis-evidence.md).

**Timeout operands that are not waits.** `WAIT` keeps its meaning: a timeout that never blocks when it is zero, which the workload reports as `no_wait`. Many real blocking waits do not meet it, so train 3 adds `TIMEOUT(kernel, symbol, index)` for them: the timeout of a blocking service at which zero still blocks (at least until the next tick, or on a lock taken before the timeout is read), is not a valid value, or bounds something other than the caller. FirmInspector does not classify `TIMEOUT` operands, and a symbol has at most one of the two rows. FirmBOLT's coverage check (design §4 (d)) reads both. Each new row was checked in the source tree named in the evidence document:

| kernel | row | index | why |
| --- | --- | --- | --- |
| nuttx | TIMEOUT `nxmutex_timedlock` | 1 | a zero timeout becomes an absolute time of now (libs/libc/misc/lib_mutex.c:391-396); `nxsem_clockwait` then starts the watchdog and blocks in `nxsem_wait` until it fires (sched/semaphore/sem_clockwait.c:141, :149) |
| nuttx | TIMEOUT `nxrmutex_timedlock` | 1 | calls `nxmutex_timedlock` with the same timeout unless the caller holds the mutex (libs/libc/misc/lib_mutex.c:872) |
| nuttx | TIMEOUT `file_mq_ticksend` | 4 | on a full queue, `nxmq_wait_send` starts a watchdog for any ticks >= 0 and blocks until it fires (sched/mqueue/mq_sndinternal.c:153-157, :189-198): 0 ticks still blocks until the next tick |
| nuttx | TIMEOUT `file_mq_tickreceive` | 4 | the same on an empty queue in `nxmq_wait_receive` (sched/mqueue/mq_rcvinternal.c:155-157) |
| nuttx | TIMEOUT `net_sem_timedwait` | 1 | zero tries the semaphore once (`nxsem_tickwait`, net/utils/net_lock.c:86), but the call first gives up and then retakes the network lock (net/utils/net_lock.c:76, :111), and retaking it can block |
| nuttx | TIMEOUT `net_sem_timedwait_uninterruptible` | 1 | the same path with `nxsem_tickwait_uninterruptible` (net/utils/net_lock.c:90, :365) |
| nuttx | TIMEOUT `net_mutex_timedlock` | 1 | calls `nxmutex_timedlock` with the timeout (net/utils/net_lock.c:279) |
| nuttx | TIMEOUT `poll` | 2 | zero skips both waits (fs/vfs/fs_poll.c:477, :509), but `poll_setup` calls every driver's poll method first (fs/vfs/fs_poll.c:464, :346), and those take driver mutexes (`uart_poll`, drivers/serial/serial.c:1814) |
| nuttx | TIMEOUT `epoll_wait` | 3 | `epoll_setup` takes the epoll mutex before the zero test (fs/vfs/fs_epoll.c:291, :809) |
| nuttx | TIMEOUT `epoll_pwait` | 3 | the same (fs/vfs/fs_epoll.c:291, :736) |
| zephyr | TIMEOUT `z_impl_k_condvar_wait` | 2 | pends in `z_pend_curr` for every timeout (kernel/condvar.c:125); K_NO_WAIT arms a zero-tick timeout (kernel/sched.c:535-539), so the thread sleeps until the next tick |
| zephyr | TIMEOUT `z_impl_k_futex_wait` | 2 | the same once the value matches (kernel/futex.c:87) |
| zephyr | TIMEOUT `sys_sem_take` | 1 | with CONFIG_USERSPACE=y it loops on `k_futex_wait` (lib/os/sem.c:94), which pends even with K_NO_WAIT; only the CONFIG_USERSPACE=n form (lib/os/sem.c:127) polls |
| zephyr | TIMEOUT `k_mbox_put` | 2 | a synchronous send to a waiting receiver pends with K_FOREVER until the receiver takes the message (kernel/mailbox.c:261), before the K_NO_WAIT test (:270) |
| zephyr | TIMEOUT `k_work_poll_submit` | 3 | the caller never waits; the timeout bounds the work item's trigger (kernel/poll.c:781, :720-733) |
| zephyr | TIMEOUT `k_work_poll_submit_to_queue` | 4 | the same (kernel/poll.c:720-733) |
| rtthread | WAIT `rt_completion_wait_flags` | 1 | an uncompleted completion with timeout 0 returns -RT_ETIMEOUT (components/drivers/ipc/completion_up.c:87; with RT_USING_SMP, completion_mp.c:124 may yield but never suspends) |
| rtthread | WAIT `rt_completion_wait_flags_noisr` | 1 | forwards to `rt_completion_wait_flags` (components/drivers/ipc/completion_up.c:171) |
| rtthread | WAIT `rt_completion_wait` | 1 | forwards (components/drivers/ipc/completion_comm.c:79) |
| rtthread | WAIT `rt_completion_wait_noisr` | 1 | forwards (components/drivers/ipc/completion_comm.c:57) |
| rtthread | WAIT `rt_data_queue_push` | 3 | a full queue with timeout 0 returns -RT_ETIMEOUT (components/drivers/ipc/dataqueue.c:128) |
| rtthread | WAIT `rt_data_queue_pop` | 3 | an empty queue with timeout 0 returns -RT_ETIMEOUT (components/drivers/ipc/dataqueue.c:248) |
| rtthread | TIMEOUT `rt_condvar_timedwait` | 3 | `_waitq_inqueue` suspends the thread for every timeout and arms a timer unless it is RT_WAITING_FOREVER (components/drivers/ipc/condvar.c:46-53), so 0 still suspends until the next tick |
| chibios | TIMEOUT `chCondWaitTimeoutS` | 1 | TIME_IMMEDIATE is not allowed (os/rt/src/chcond.c:282, :301) |
| chibios | TIMEOUT `chCondWaitTimeout` | 1 | the same (os/rt/src/chcond.c:244) |
| chibios | TIMEOUT `chMsgWaitTimeoutS` | 0 | with no message pending it sleeps in `chSchGoSleepTimeoutS` (os/rt/src/chmsg.c:159), which does not accept TIME_IMMEDIATE |
| chibios | TIMEOUT `chMsgWaitTimeout` | 0 | the same through `chMsgWaitTimeoutS` (os/rt/include/chmsg.h:132) |
| chibios | TIMEOUT `chPipeWriteTimeout` | 3 | takes the pipe's write lock without a timeout first (os/oslib/src/chpipes.c:289) |
| chibios | TIMEOUT `chPipeReadTimeout` | 3 | takes the pipe's read lock without a timeout first (os/oslib/src/chpipes.c:354) |
| chibios | TIMEOUT `chSchGoSleepTimeoutS` | 1 | passes the timeout to `chVTDoSetI`, which does not accept TIME_IMMEDIATE (os/rt/src/chschd.c:367, os/rt/src/chvt.c:282) |

**Rows moved from FirmBOLT.** Every `API`, `TYPE` and `LAYER` row of FirmBOLT's `staged.def` files (47 rows) is now in `apis.def`, unchanged, with its evidence. Each kernel's former staged `LAYER` rows come before its other `LAYER` rows, the order in which FirmBOLT read them, so rule closures keep their edge order.

**Requests not taken.** RT-Thread asked for `rt_thread_init` and `rt_thread_create`, and RTX5 for `osThreadNew`, to become thread services. They stay `ENTRY` only: a task creator is not a service (above), because both FirmBOLT planners still version services by name, which breaks the plugin's exact-name task discovery. They can join once both planners skip `ENTRY` symbols. The Zephyr request for `WAIT` rows on `sys_sem_take`, `z_impl_k_futex_wait`, `z_impl_k_condvar_wait` and `k_mbox_put`, and the RT-Thread one for `rt_condvar_timedwait`, became `TIMEOUT` rows, since zero does not make those calls poll.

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
- **NuttX evaluation.** `tests/evaluation/nuttx` was measured with the previous two NuttX rows and should be rerun.
- **Task creators and rules on them (for the integrator).** Design §1's `RULE(zephyr, thread, create_now, z_impl_k_thread_create, "delay=K_NO_WAIT", ...)` names a creator. Design §4(e) requires a rule's symbol to be a catalog service with an `API` row, and creators are not services (see above), so that rule cannot pass validity. FirmInspector also builds DWARF parameter layouts only for services (`parameter_layouts`, `linked/workload/arguments.py:115`), so a creator call gets no `constants`, and in DWARF `verify` mode a rule on a creator has nothing to check its bound parameter against. One of these is needed: (1) list creators in `SERVICES` once both FirmBOLT planners leave `ENTRY` symbols unversioned, so the plugin's exact-name task discovery is not broken by `<name>.<kernel>`; (2) let §4(e) accept a symbol with an `ENTRY` and an `API` row, and give `ENTRY` symbols DWARF layouts in FirmInspector; or (3) drop `create_now`. The `z_impl_k_thread_create` `API` row and its inward `LAYER` to `thread_schedule_new` serve any of the three.
- **Signal handlers and cancellation cleanup.** NuttX runs signal handlers and cancellation cleanup at cancellation points inside its blocking calls. Like a notification hook, that code is no walk edge, but no rule marks those calls incomplete yet.
- **Application WAIT sites still unknown with `-O4`'s contracts.** Zephyr `-O2` has 10 `unknown` sites: `pp_reader_entry` (`z_impl_k_pipe_read`, 0x828), `pp_*_writer` and `poll_feeder` (`z_impl_k_pipe_write`, 0x87a, 0x8ce, 0x90c), `mb_*receiver_entry` (`k_mbox_get`, 0x950, 0x990), `test_mbox` (`k_mbox_get`, 0x4078, 0x40b4, 0x4162) and `k_work_queue_stop` (`z_impl_k_thread_join`, 0xc6c6). At the pipe and mailbox sites checked (0x828, 0x950, 0x4078), GCC stores the 8-byte `k_timeout_t` with `STRD` and then stores to a global object (`str r3, [r4, #16]` with a literal base, or through a register holding the object's address), which clears every stack fact: proving that store disjoint from the stack needs an object-isolation rule like the one the legacy `thumb_sites` uses. `k_work_queue_stop` passes its own timeout parameter on (R2 and R3 from its caller), a forwarding layer. ThreadX `-O2` `main_entry` at 0x23fa is also `unknown`; its cause was not checked.

These are settled:

- **Subsystem vocabulary.** The core names above replace the kernel-specific names that the verified rows used for the same groups.
- **Thread creators as services.** Every kernel now keeps them as `ENTRY` only, as described above.
- **ChibiOS without DWARF.** Settled by the `API`-row positions described above.
- **Old anchors in FirmBOLT fixtures.** FirmBOLT updates these in the same change that moves its FirmInspector pin.
- **LAYER direction.** A `call` or `trap` row has no direction. The evidence marks each pair as forwarding or not, and the tests keep non-forwarding `call` pairs off every outward path from a service. A pair that must be followed only inward even though its callee is a service is an `inward` row (catalog train 3; see the docstring of `firminspector.linked.catalog`).
- **Optional notification hooks.** The services stay; FirmInspector marks a call incomplete when the image registers the hook (see "Notification hooks" above). That covers the ThreadX notify callbacks, RT-Thread's data-queue `evt_notify` and hook words, and Zephyr's timer `stop_fn`.
- **NuttX and ChibiOS wait sites without constants.** The entry scan stays narrow on every vehicle, and `call_arguments` keeps words across STRD, a callee-saved R9, calls whose callee never writes the register and returns once through its own frame (not `setjmp` or a context switch), CLZ and interrupt masks. These catalog-train-2 rules, and the entry-scan refinements, apply to the six direct-services kernels only (`literals.direct_services_kernel`); FreeRTOS images and images with no detected kernel keep catalog train 1's call words and scan, so their receipts do not change. With `-O4`'s contracts most of the vehicles' application `WAIT` sites are classified; most remaining `unknown` sites are layers that forward their own parameter (see the open question on Zephyr `-O2` below for the rest).
- **RT-Thread `_prio` waits.** Their timeout is C index 4, which is `[sp+0]` in both the `API` row and DWARF. Without DWARF, that slot is read only when stack arguments are enabled.
