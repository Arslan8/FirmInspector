# Evidence for `apis.def`

Every `API`, `TYPE` and `LAYER` row in [`apis.def`](../../src/firminspector/linked/catalog/apis.def) has its evidence below. The row format is specified in the docstring of [`firminspector.linked.catalog`](../../src/firminspector/linked/catalog/__init__.py), and the catalog's mapping decisions are in [the catalog notes](README.md). Each row is true at the kernel version in the table below.

| kernel | version | source tree (paths below are relative to it) |
| --- | --- | --- |
| threadx | Eclipse ThreadX v6.4.2_rel, commit 06dabb0ad0403f59889ce85eeb3d48dbd9d3759b | `threadx` |
| zephyr | Zephyr 4.3.0-rc1, commit c908d12ebc2baa679d0f5b8e31eeb459ea93caff | `zephyr`; `vehicle:` paths are in the vehicle's -O0 build output (CONFIG_USERSPACE=n) |
| rtthread | RT-Thread 5.3.1, commit ed686ba95b5e8fb45910efc638544e43ffba89e2 | `rt-thread` |
| nuttx | Apache NuttX 12.8.0, commit 3bf704ad13285ab681e41fb6f90213c552b131de | `nuttx` |
| rtx5 | Keil RTX5 V5.9.0, CMSIS-RTX commit 265e49292532135cb35c202c70d3aa68393bd6d8; CMSIS_6 v6.4.0 af1b110e46a1720349f6f125e386e126767699bd | `CMSIS-RTX`; CMSIS_6 paths are named as such |
| chibios | ChibiOS 21.11.3 (RT 7.0.4, OSLIB 1.3.1), release archive sha256 23df580e65dfed54c1acbf87ca2e2aa80ab09fdd07e592b40d31c4ea9328547c | `ChibiOS_21.11.3` |

## Method

**Prototype.** The parameter names and C types come from the function's definition in the source tree. The *definition* column gives its file and line. The Zephyr `k_*` syscall wrappers are the generated stubs `return z_impl_k_*(...)` at CONFIG_USERSPACE=n, so their column gives the generated header line and the `__syscall` declaration. Assembly functions give the label line and their C declaration.

**Class.** A pointer, array or function pointer is `p`. An integer or enumeration of at most 4 bytes is `w`, and an 8-byte integer is `d`. A parameter whose typedef chain names a `TYPE` row of the kernel takes that type's name as its class. A function that is variadic, returns an aggregate in memory, or takes another aggregate by value has no `API` row, and the services without a row are listed with the reason.

**DWARF cross-check.** The column names each vehicle ELF, built with `-g`, in which a `DW_TAG_subprogram` with this name has the same number of parameters, the same parameter names (where DWARF names them) and the same classes, using the class rule on the DWARF types. *declaration DIE* means that only declarations, not a definition, describe the function in those ELFs. *source only* means no ELF has a prototyped DIE for the function, because the vehicles do not configure it. No DIE in any ELF disagrees with any row. `tests/test_catalog.py` repeats this check on the same ELFs, and skips it when they are absent:

| kernel | ELFs (under `/data/rtos-build/<kernel>-vehicle/out/`) |
| --- | --- |
| threadx | `threadx-vehicle-O0.elf`, `threadx-vehicle-O2.elf`, `threadx-vehicle-O0-noerrcheck.elf`, `threadx-vehicle-lto.elf` |
| zephyr | `zephyr-vehicle-O0.elf`, `zephyr-vehicle-O2.elf`, `lto/zephyr-vehicle-lto-O2.elf` |
| rtthread | `rtthread-vehicle-O0.elf`, `rtthread-vehicle-O2.elf`, `rtthread-vehicle-lto.elf` |
| nuttx | `elf/nuttx-vehicle-qemu-O0.elf`, `elf/nuttx-vehicle-qemu-O2.elf`, `elf/nuttx-vehicle-f429-O0.elf`, `elf/nuttx-vehicle-f429-O2.elf` |
| rtx5 | `rtx5-vehicle-O0.elf`, `rtx5-vehicle-O2.elf`, `rtx5-vehicle-lto-O2.elf` |
| chibios | `chibios-vehicle-O0.elf`, `chibios-vehicle-O2.elf`, `chibios-vehicle-lto.elf` |

**TYPE.** The typedef that selects the width, the configuration default and the vehicle's own setting.

**LAYER.** For each pair a row resolves to, the call through which `outer` reaches `inner`, and whether `outer` forwards its leading parameters to `inner` in the same positions (the *forwards* column). For a `trap` row, the evidence is the `__svc<Name>` call and the `SVC0_<n>` line that binds `__svc<Name>` to `svcRtx<Name>` (the vehicle has `RTX_SVC_PTR_CHECK` off, so r12 holds `svcRtx<Name>` itself).

- *yes*: every leading parameter of `outer` is passed unchanged at its own position. Where `outer` passes the address of its object's first member (offset 0), that is the same word, and the evidence names the member. Such a pair may be followed in either direction.
- *no*: `outer` changes a leading position, so the pair may be followed only inward, from `outer` to its callee `inner`. The evidence shows the call's arguments. The tests check that no `call` pair marked *no* lies on an outward path from a catalog service, and that every pair of a `%` row and of a `trap` row is marked *yes*.

An `inward` row (catalog train 3) is a call that consumers follow only inward, whatever its *forwards* column says, so its `inner` may be a service that rules start from. A pair is `inward` when `outer` does not forward (the ChibiOS mailbox, pipe, condition-variable and message waits, which move their timeout to another position before calling `chThdEnqueueTimeoutS`, `chThdSuspendTimeoutS` or `chSchGoSleepTimeoutS`; the Zephyr `k_work_schedule`, `k_work_reschedule` and `k_work_poll_submit`, which insert the system work queue), or when `outer` takes fewer parameters than `inner` and passes a value of its own in the remaining ones (RT-Thread `rt_mb_send` and `rt_mq_send` and their `_interruptible` and `_killable` forms pass a zero timeout, so a rule that binds the timeout of `rt_mb_send_wait` must not match calls of `rt_mb_send` by C parameter). The tests check exactly that, and that an `inward` row names no `%`.

A `%` row resolves only to pairs each of whose symbols is a catalog service or has an `API` row, and it forwards for every such pair. Where a pattern would be false for one pair, explicit rows replace it:

- ChibiOS `ch% ch%S`: `chMtxUnlock` (os/rt/src/chmtx.c:326) does not call `chMtxUnlockS` (:413).
- RTX5 `os% svcRtx%` (trap): `osThreadTerminateZone` (Source/rtx_thread.c:2718) calls `svcRtxThreadTerminateZone` directly at :2724 and does not trap.
- RT-Thread `rt_% _rt_%`: `rt_mq_send_wait` and `rt_mq_recv` and their `_interruptible` and `_killable` forms insert a priority before the timeout when they call `_rt_mq_send_wait` and `_rt_mq_recv`. Their rows are explicit and marked *no*. The `_prio` variants forward everything.

The label after each `API` symbol is its `SERVICES` subsystem. *ENTRY only* marks a task creator with an `ENTRY` row that is not a service. *layer helper* marks a function with an `API` row only so that a `LAYER` pair resolves.

## threadx

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `_tx_thread_delete` (thread) | `thread_ptr:p` | common/src/tx_thread_delete.c:73 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_delete` (thread) | `thread_ptr:p` | common/src/txe_thread_delete.c:72 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_resume` (thread) | `thread_ptr:p` | common/src/tx_thread_resume.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_resume` (thread) | `thread_ptr:p` | common/src/txe_thread_resume.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_suspend` (thread) | `thread_ptr:p` | common/src/tx_thread_suspend.c:78 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_suspend` (thread) | `thread_ptr:p` | common/src/txe_thread_suspend.c:73 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_terminate` (thread) | `thread_ptr:p` | common/src/tx_thread_terminate.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_terminate` (thread) | `thread_ptr:p` | common/src/txe_thread_terminate.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_reset` (thread) | `thread_ptr:p` | common/src/tx_thread_reset.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_reset` (thread) | `thread_ptr:p` | common/src/txe_thread_reset.c:73 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_wait_abort` (thread) | `thread_ptr:p` | common/src/tx_thread_wait_abort.c:78 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_wait_abort` (thread) | `thread_ptr:p` | common/src/txe_thread_wait_abort.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_priority_change` (thread) | `thread_ptr:p new_priority:w old_priority:p` | common/src/tx_thread_priority_change.c:88 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_priority_change` (thread) | `thread_ptr:p new_priority:w old_priority:p` | common/src/txe_thread_priority_change.c:77 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_preemption_change` (thread) | `thread_ptr:p new_threshold:w old_threshold:p` | common/src/tx_thread_preemption_change.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_preemption_change` (thread) | `thread_ptr:p new_threshold:w old_threshold:p` | common/src/txe_thread_preemption_change.c:76 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_time_slice_change` (thread) | `thread_ptr:p new_time_slice:w old_time_slice:p` | common/src/tx_thread_time_slice_change.c:77 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_time_slice_change` (thread) | `thread_ptr:p new_time_slice:w old_time_slice:p` | common/src/txe_thread_time_slice_change.c:76 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_identify` (thread) | `(none)` | common/src/tx_thread_identify.c:75 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_info_get` (thread) | `thread_ptr:p name:p state:p run_count:p priority:p preemption_threshold:p time_slice:p next_thread:p next_suspended_thread:p` | common/src/tx_thread_info_get.c:82 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_info_get` (thread) | `thread_ptr:p name:p state:p run_count:p priority:p preemption_threshold:p time_slice:p next_thread:p next_suspended_thread:p` | common/src/txe_thread_info_get.c:84 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_entry_exit_notify` (thread) | `thread_ptr:p thread_entry_exit_notify:p` | common/src/tx_thread_entry_exit_notify.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_entry_exit_notify` (thread) | `thread_ptr:p thread_entry_exit_notify:p` | common/src/txe_thread_entry_exit_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_stack_error_notify` (thread) | `stack_error_handler:p` | common/src/tx_thread_stack_error_notify.c:85 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_thread_performance_info_get` (thread) | `thread_ptr:p resumptions:p suspensions:p solicited_preemptions:p interrupt_preemptions:p priority_inversions:p time_slices:p relinquishes:p timeouts:p wait_aborts:p last_preempted_by:p` | common/src/tx_thread_performance_info_get.c:99 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_thread_performance_system_info_get` (thread) | `resumptions:p suspensions:p solicited_preemptions:p interrupt_preemptions:p priority_inversions:p time_slices:p relinquishes:p timeouts:p wait_aborts:p non_idle_returns:p idle_returns:p` | common/src/tx_thread_performance_system_info_get.c:99 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_thread_smp_core_exclude` (thread) | `thread_ptr:p exclusion_map:w` | common_smp/src/tx_thread_smp_core_exclude.c:77 | source only |
| `_tx_thread_smp_core_exclude_get` (thread) | `thread_ptr:p exclusion_map_ptr:p` | common_smp/src/tx_thread_smp_core_exclude_get.c:73 | source only |
| `_tx_thread_relinquish` (scheduler) | `(none)` | common/src/tx_thread_relinquish.c:77 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_relinquish` (scheduler) | `(none)` | common/src/txe_thread_relinquish.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_thread_sleep` (scheduler) | `timer_ticks:w` | common/src/tx_thread_sleep.c:73 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_time_get` (scheduler) | `(none)` | common/src/tx_time_get.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_time_set` (scheduler) | `new_time:w` | common/src/tx_time_set.c:72 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_initialize_kernel_enter` (scheduler) | `(none)` | common/src/tx_initialize_kernel_enter.c:101 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_get` (semaphore) | `semaphore_ptr:p wait_option:w` | common/src/tx_semaphore_get.c:75 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_get` (semaphore) | `semaphore_ptr:p wait_option:w` | common/src/txe_semaphore_get.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_put` (semaphore) | `semaphore_ptr:p` | common/src/tx_semaphore_put.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_put` (semaphore) | `semaphore_ptr:p` | common/src/txe_semaphore_put.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_ceiling_put` (semaphore) | `semaphore_ptr:p ceiling:w` | common/src/tx_semaphore_ceiling_put.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_ceiling_put` (semaphore) | `semaphore_ptr:p ceiling:w` | common/src/txe_semaphore_ceiling_put.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_prioritize` (semaphore) | `semaphore_ptr:p` | common/src/tx_semaphore_prioritize.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_prioritize` (semaphore) | `semaphore_ptr:p` | common/src/txe_semaphore_prioritize.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_create` (semaphore) | `semaphore_ptr:p name_ptr:p initial_count:w` | common/src/tx_semaphore_create.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_create` (semaphore) | `semaphore_ptr:p name_ptr:p initial_count:w semaphore_control_block_size:w` | common/src/txe_semaphore_create.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_delete` (semaphore) | `semaphore_ptr:p` | common/src/tx_semaphore_delete.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_delete` (semaphore) | `semaphore_ptr:p` | common/src/txe_semaphore_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_put_notify` (semaphore) | `semaphore_ptr:p semaphore_put_notify:p` | common/src/tx_semaphore_put_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_put_notify` (semaphore) | `semaphore_ptr:p semaphore_put_notify:p` | common/src/txe_semaphore_put_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_info_get` (semaphore) | `semaphore_ptr:p name:p current_value:p first_suspended:p suspended_count:p next_semaphore:p` | common/src/tx_semaphore_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_semaphore_info_get` (semaphore) | `semaphore_ptr:p name:p current_value:p first_suspended:p suspended_count:p next_semaphore:p` | common/src/txe_semaphore_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_semaphore_performance_info_get` (semaphore) | `semaphore_ptr:p puts:p gets:p suspensions:p timeouts:p` | common/src/tx_semaphore_performance_info_get.c:82 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_semaphore_performance_system_info_get` (semaphore) | `puts:p gets:p suspensions:p timeouts:p` | common/src/tx_semaphore_performance_system_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_mutex_get` (mutex) | `mutex_ptr:p wait_option:w` | common/src/tx_mutex_get.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_get` (mutex) | `mutex_ptr:p wait_option:w` | common/src/txe_mutex_get.c:78 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_put` (mutex) | `mutex_ptr:p` | common/src/tx_mutex_put.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_put` (mutex) | `mutex_ptr:p` | common/src/txe_mutex_put.c:73 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_create` (mutex) | `mutex_ptr:p name_ptr:p inherit:w` | common/src/tx_mutex_create.c:75 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_create` (mutex) | `mutex_ptr:p name_ptr:p inherit:w mutex_control_block_size:w` | common/src/txe_mutex_create.c:81 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_delete` (mutex) | `mutex_ptr:p` | common/src/tx_mutex_delete.c:77 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_delete` (mutex) | `mutex_ptr:p` | common/src/txe_mutex_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_prioritize` (mutex) | `mutex_ptr:p` | common/src/tx_mutex_prioritize.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_prioritize` (mutex) | `mutex_ptr:p` | common/src/txe_mutex_prioritize.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_info_get` (mutex) | `mutex_ptr:p name:p count:p owner:p first_suspended:p suspended_count:p next_mutex:p` | common/src/tx_mutex_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_mutex_info_get` (mutex) | `mutex_ptr:p name:p count:p owner:p first_suspended:p suspended_count:p next_mutex:p` | common/src/txe_mutex_info_get.c:81 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_mutex_performance_info_get` (mutex) | `mutex_ptr:p puts:p gets:p suspensions:p timeouts:p inversions:p inheritances:p` | common/src/tx_mutex_performance_info_get.c:85 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_mutex_performance_system_info_get` (mutex) | `puts:p gets:p suspensions:p timeouts:p inversions:p inheritances:p` | common/src/tx_mutex_performance_system_info_get.c:84 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_queue_receive` (queue) | `queue_ptr:p destination_ptr:p wait_option:w` | common/src/tx_queue_receive.c:81 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_receive` (queue) | `queue_ptr:p destination_ptr:p wait_option:w` | common/src/txe_queue_receive.c:79 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_send` (queue) | `queue_ptr:p source_ptr:p wait_option:w` | common/src/tx_queue_send.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_send` (queue) | `queue_ptr:p source_ptr:p wait_option:w` | common/src/txe_queue_send.c:77 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_front_send` (queue) | `queue_ptr:p source_ptr:p wait_option:w` | common/src/tx_queue_front_send.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_front_send` (queue) | `queue_ptr:p source_ptr:p wait_option:w` | common/src/txe_queue_front_send.c:77 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_flush` (queue) | `queue_ptr:p` | common/src/tx_queue_flush.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_flush` (queue) | `queue_ptr:p` | common/src/txe_queue_flush.c:72 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_create` (queue) | `queue_ptr:p name_ptr:p message_size:w queue_start:p queue_size:w` | common/src/tx_queue_create.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_create` (queue) | `queue_ptr:p name_ptr:p message_size:w queue_start:p queue_size:w queue_control_block_size:w` | common/src/txe_queue_create.c:82 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_delete` (queue) | `queue_ptr:p` | common/src/tx_queue_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_delete` (queue) | `queue_ptr:p` | common/src/txe_queue_delete.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_prioritize` (queue) | `queue_ptr:p` | common/src/tx_queue_prioritize.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_prioritize` (queue) | `queue_ptr:p` | common/src/txe_queue_prioritize.c:70 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_send_notify` (queue) | `queue_ptr:p queue_send_notify:p` | common/src/tx_queue_send_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_send_notify` (queue) | `queue_ptr:p queue_send_notify:p` | common/src/txe_queue_send_notify.c:73 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_info_get` (queue) | `queue_ptr:p name:p enqueued:p available_storage:p first_suspended:p suspended_count:p next_queue:p` | common/src/tx_queue_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_queue_info_get` (queue) | `queue_ptr:p name:p enqueued:p available_storage:p first_suspended:p suspended_count:p next_queue:p` | common/src/txe_queue_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_queue_performance_info_get` (queue) | `queue_ptr:p messages_sent:p messages_received:p empty_suspensions:p full_suspensions:p full_errors:p timeouts:p` | common/src/tx_queue_performance_info_get.c:84 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_queue_performance_system_info_get` (queue) | `messages_sent:p messages_received:p empty_suspensions:p full_suspensions:p full_errors:p timeouts:p` | common/src/tx_queue_performance_system_info_get.c:84 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_event_flags_get` (event) | `group_ptr:p requested_flags:w get_option:w actual_flags_ptr:p wait_option:w` | common/src/tx_event_flags_get.c:86 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_get` (event) | `group_ptr:p requested_flags:w get_option:w actual_flags_ptr:p wait_option:w` | common/src/txe_event_flags_get.c:83 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_set` (event) | `group_ptr:p flags_to_set:w set_option:w` | common/src/tx_event_flags_set.c:83 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_set` (event) | `group_ptr:p flags_to_set:w set_option:w` | common/src/txe_event_flags_set.c:76 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_create` (event) | `group_ptr:p name_ptr:p` | common/src/tx_event_flags_create.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_create` (event) | `group_ptr:p name_ptr:p event_control_block_size:w` | common/src/txe_event_flags_create.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_delete` (event) | `group_ptr:p` | common/src/tx_event_flags_delete.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_delete` (event) | `group_ptr:p` | common/src/txe_event_flags_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_set_notify` (event) | `group_ptr:p events_set_notify:p` | common/src/tx_event_flags_set_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_set_notify` (event) | `group_ptr:p events_set_notify:p` | common/src/txe_event_flags_set_notify.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_info_get` (event) | `group_ptr:p name:p current_flags:p first_suspended:p suspended_count:p next_group:p` | common/src/tx_event_flags_info_get.c:81 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_event_flags_info_get` (event) | `group_ptr:p name:p current_flags:p first_suspended:p suspended_count:p next_group:p` | common/src/txe_event_flags_info_get.c:82 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_event_flags_performance_info_get` (event) | `group_ptr:p sets:p gets:p suspensions:p timeouts:p` | common/src/tx_event_flags_performance_info_get.c:83 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_event_flags_performance_system_info_get` (event) | `sets:p gets:p suspensions:p timeouts:p` | common/src/tx_event_flags_performance_system_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_timer_activate` (timer) | `timer_ptr:p` | common/src/tx_timer_activate.c:73 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_activate` (timer) | `timer_ptr:p` | common/src/txe_timer_activate.c:73 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_deactivate` (timer) | `timer_ptr:p` | common/src/tx_timer_deactivate.c:71 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_deactivate` (timer) | `timer_ptr:p` | common/src/txe_timer_deactivate.c:72 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_change` (timer) | `timer_ptr:p initial_ticks:w reschedule_ticks:w` | common/src/tx_timer_change.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_change` (timer) | `timer_ptr:p initial_ticks:w reschedule_ticks:w` | common/src/txe_timer_change.c:78 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_create` (timer) | `timer_ptr:p name_ptr:p expiration_function:p expiration_input:w initial_ticks:w reschedule_ticks:w auto_activate:w` | common/src/tx_timer_create.c:77 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_create` (timer) | `timer_ptr:p name_ptr:p expiration_function:p expiration_input:w initial_ticks:w reschedule_ticks:w auto_activate:w timer_control_block_size:w` | common/src/txe_timer_create.c:84 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_delete` (timer) | `timer_ptr:p` | common/src/tx_timer_delete.c:71 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_delete` (timer) | `timer_ptr:p` | common/src/txe_timer_delete.c:74 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_info_get` (timer) | `timer_ptr:p name:p active:p remaining_ticks:p reschedule_ticks:p next_timer:p` | common/src/tx_timer_info_get.c:78 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_timer_info_get` (timer) | `timer_ptr:p name:p active:p remaining_ticks:p reschedule_ticks:p next_timer:p` | common/src/txe_timer_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_timer_performance_info_get` (timer) | `timer_ptr:p activates:p reactivates:p deactivates:p expirations:p expiration_adjusts:p` | common/src/tx_timer_performance_info_get.c:85 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_timer_performance_system_info_get` (timer) | `activates:p reactivates:p deactivates:p expirations:p expiration_adjusts:p` | common/src/tx_timer_performance_system_info_get.c:82 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_timer_smp_core_exclude` (timer) | `timer_ptr:p exclusion_map:w` | common_smp/src/tx_timer_smp_core_exclude.c:76 | source only |
| `_tx_timer_smp_core_exclude_get` (timer) | `timer_ptr:p exclusion_map_ptr:p` | common_smp/src/tx_timer_smp_core_exclude_get.c:73 | source only |
| `_tx_byte_allocate` (memory) | `pool_ptr:p memory_ptr:p memory_size:w wait_option:w` | common/src/tx_byte_allocate.c:81 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_allocate` (memory) | `pool_ptr:p memory_ptr:p memory_size:w wait_option:w` | common/src/txe_byte_allocate.c:82 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_release` (memory) | `memory_ptr:p` | common/src/tx_byte_release.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_release` (memory) | `memory_ptr:p` | common/src/txe_byte_release.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_pool_create` (memory) | `pool_ptr:p name_ptr:p pool_start:p pool_size:w` | common/src/tx_byte_pool_create.c:75 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_pool_create` (memory) | `pool_ptr:p name_ptr:p pool_start:p pool_size:w pool_control_block_size:w` | common/src/txe_byte_pool_create.c:83 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_pool_delete` (memory) | `pool_ptr:p` | common/src/tx_byte_pool_delete.c:80 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_pool_delete` (memory) | `pool_ptr:p` | common/src/txe_byte_pool_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_pool_prioritize` (memory) | `pool_ptr:p` | common/src/tx_byte_pool_prioritize.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_pool_prioritize` (memory) | `pool_ptr:p` | common/src/txe_byte_pool_prioritize.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_pool_info_get` (memory) | `pool_ptr:p name:p available_bytes:p fragments:p first_suspended:p suspended_count:p next_pool:p` | common/src/tx_byte_pool_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_byte_pool_info_get` (memory) | `pool_ptr:p name:p available_bytes:p fragments:p first_suspended:p suspended_count:p next_pool:p` | common/src/txe_byte_pool_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_byte_pool_performance_info_get` (memory) | `pool_ptr:p allocates:p releases:p fragments_searched:p merges:p splits:p suspensions:p timeouts:p` | common/src/tx_byte_pool_performance_info_get.c:90 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_byte_pool_performance_system_info_get` (memory) | `allocates:p releases:p fragments_searched:p merges:p splits:p suspensions:p timeouts:p` | common/src/tx_byte_pool_performance_system_info_get.c:87 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_block_allocate` (memory) | `pool_ptr:p block_ptr:p wait_option:w` | common/src/tx_block_allocate.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_allocate` (memory) | `pool_ptr:p block_ptr:p wait_option:w` | common/src/txe_block_allocate.c:79 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_release` (memory) | `block_ptr:p` | common/src/tx_block_release.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_release` (memory) | `block_ptr:p` | common/src/txe_block_release.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_pool_create` (memory) | `pool_ptr:p name_ptr:p block_size:w pool_start:p pool_size:w` | common/src/tx_block_pool_create.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_pool_create` (memory) | `pool_ptr:p name_ptr:p block_size:w pool_start:p pool_size:w pool_control_block_size:w` | common/src/txe_block_pool_create.c:84 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_pool_delete` (memory) | `pool_ptr:p` | common/src/tx_block_pool_delete.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_pool_delete` (memory) | `pool_ptr:p` | common/src/txe_block_pool_delete.c:75 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_pool_prioritize` (memory) | `pool_ptr:p` | common/src/tx_block_pool_prioritize.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_pool_prioritize` (memory) | `pool_ptr:p` | common/src/txe_block_pool_prioritize.c:71 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_pool_info_get` (memory) | `pool_ptr:p name:p available_blocks:p total_blocks:p first_suspended:p suspended_count:p next_pool:p` | common/src/tx_block_pool_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_block_pool_info_get` (memory) | `pool_ptr:p name:p available_blocks:p total_blocks:p first_suspended:p suspended_count:p next_pool:p` | common/src/txe_block_pool_info_get.c:80 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_block_pool_performance_info_get` (memory) | `pool_ptr:p allocates:p releases:p suspensions:p timeouts:p` | common/src/tx_block_pool_performance_info_get.c:82 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_block_pool_performance_system_info_get` (memory) | `allocates:p releases:p suspensions:p timeouts:p` | common/src/tx_block_pool_performance_system_info_get.c:79 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_enable` (trace) | `trace_buffer_start:p trace_buffer_size:w registry_entries:w` | common/src/tx_trace_enable.c:85 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_disable` (trace) | `(none)` | common/src/tx_trace_disable.c:70 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_event_filter` (trace) | `event_filter_bits:w` | common/src/tx_trace_event_filter.c:73 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_event_unfilter` (trace) | `event_unfilter_bits:w` | common/src/tx_trace_event_unfilter.c:73 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_isr_enter_insert` (trace) | `isr_id:w` | common/src/tx_trace_isr_enter_insert.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_trace_isr_exit_insert` (trace) | `isr_id:w` | common/src/tx_trace_isr_exit_insert.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_tx_trace_buffer_full_notify` (trace) | `full_buffer_callback:p` | common/src/tx_trace_buffer_full_notify.c:76 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_user_event_insert` (trace) | `event_id:w info_field_1:w info_field_2:w info_field_3:w info_field_4:w` | common/src/tx_trace_user_event_insert.c:74 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2 |
| `_tx_trace_interrupt_control` (trace) | `new_posture:w` | common/src/tx_trace_interrupt_control.c:72 | source only |
| `_tx_thread_create` (ENTRY only) | `thread_ptr:p name_ptr:p entry_function:p entry_input:w stack_start:p stack_size:w priority:w preempt_threshold:w time_slice:w auto_start:w` | common/src/tx_thread_create.c:96 | threadx-vehicle-O0, threadx-vehicle-O0-noerrcheck, threadx-vehicle-O2, threadx-vehicle-lto |
| `_txe_thread_create` (ENTRY only) | `thread_ptr:p name_ptr:p entry_function:p entry_input:w stack_start:p stack_size:w priority:w preempt_threshold:w time_slice:w auto_start:w thread_control_block_size:w` | common/src/txe_thread_create.c:89 | threadx-vehicle-O0, threadx-vehicle-O2, threadx-vehicle-lto |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `call _txe_% _tx_%` | `_txe_block_allocate` → `_tx_block_allocate` | yes | _txe_block_allocate calls _tx_block_allocate at common/src/txe_block_allocate.c:155, common_smp/src/txe_block_allocate.c:155 |
| `call _txe_% _tx_%` | `_txe_block_pool_create` → `_tx_block_pool_create` | yes | _txe_block_pool_create calls _tx_block_pool_create at common/src/txe_block_pool_create.c:222, common_smp/src/txe_block_pool_create.c:222 |
| `call _txe_% _tx_%` | `_txe_block_pool_delete` → `_tx_block_pool_delete` | yes | _txe_block_pool_delete calls _tx_block_pool_delete at common/src/txe_block_pool_delete.c:137, common_smp/src/txe_block_pool_delete.c:137 |
| `call _txe_% _tx_%` | `_txe_block_pool_info_get` → `_tx_block_pool_info_get` | yes | _txe_block_pool_info_get calls _tx_block_pool_info_get at common/src/txe_block_pool_info_get.c:108, common_smp/src/txe_block_pool_info_get.c:108 |
| `call _txe_% _tx_%` | `_txe_block_pool_prioritize` → `_tx_block_pool_prioritize` | yes | _txe_block_pool_prioritize calls _tx_block_pool_prioritize at common/src/txe_block_pool_prioritize.c:96, common_smp/src/txe_block_pool_prioritize.c:96 |
| `call _txe_% _tx_%` | `_txe_block_release` → `_tx_block_release` | yes | _txe_block_release calls _tx_block_release at common/src/txe_block_release.c:117, common_smp/src/txe_block_release.c:117 |
| `call _txe_% _tx_%` | `_txe_byte_allocate` → `_tx_byte_allocate` | yes | _txe_byte_allocate calls _tx_byte_allocate at common/src/txe_byte_allocate.c:194, common_smp/src/txe_byte_allocate.c:194 |
| `call _txe_% _tx_%` | `_txe_byte_pool_create` → `_tx_byte_pool_create` | yes | _txe_byte_pool_create calls _tx_byte_pool_create at common/src/txe_byte_pool_create.c:217, common_smp/src/txe_byte_pool_create.c:217 |
| `call _txe_% _tx_%` | `_txe_byte_pool_delete` → `_tx_byte_pool_delete` | yes | _txe_byte_pool_delete calls _tx_byte_pool_delete at common/src/txe_byte_pool_delete.c:135, common_smp/src/txe_byte_pool_delete.c:135 |
| `call _txe_% _tx_%` | `_txe_byte_pool_info_get` → `_tx_byte_pool_info_get` | yes | _txe_byte_pool_info_get calls _tx_byte_pool_info_get at common/src/txe_byte_pool_info_get.c:107, common_smp/src/txe_byte_pool_info_get.c:107 |
| `call _txe_% _tx_%` | `_txe_byte_pool_prioritize` → `_tx_byte_pool_prioritize` | yes | _txe_byte_pool_prioritize calls _tx_byte_pool_prioritize at common/src/txe_byte_pool_prioritize.c:96, common_smp/src/txe_byte_pool_prioritize.c:96 |
| `call _txe_% _tx_%` | `_txe_byte_release` → `_tx_byte_release` | yes | _txe_byte_release calls _tx_byte_release at common/src/txe_byte_release.c:130, common_smp/src/txe_byte_release.c:130 |
| `call _txe_% _tx_%` | `_txe_event_flags_create` → `_tx_event_flags_create` | yes | _txe_event_flags_create calls _tx_event_flags_create at common/src/txe_event_flags_create.c:198, common_smp/src/txe_event_flags_create.c:198 |
| `call _txe_% _tx_%` | `_txe_event_flags_delete` → `_tx_event_flags_delete` | yes | _txe_event_flags_delete calls _tx_event_flags_delete at common/src/txe_event_flags_delete.c:137, common_smp/src/txe_event_flags_delete.c:137 |
| `call _txe_% _tx_%` | `_txe_event_flags_get` → `_tx_event_flags_get` | yes | _txe_event_flags_get calls _tx_event_flags_get at common/src/txe_event_flags_get.c:172, common_smp/src/txe_event_flags_get.c:172 |
| `call _txe_% _tx_%` | `_txe_event_flags_info_get` → `_tx_event_flags_info_get` | yes | _txe_event_flags_info_get calls _tx_event_flags_info_get at common/src/txe_event_flags_info_get.c:109, common_smp/src/txe_event_flags_info_get.c:109 |
| `call _txe_% _tx_%` | `_txe_event_flags_set` → `_tx_event_flags_set` | yes | _txe_event_flags_set calls _tx_event_flags_set at common/src/txe_event_flags_set.c:121, common_smp/src/txe_event_flags_set.c:121 |
| `call _txe_% _tx_%` | `_txe_event_flags_set_notify` → `_tx_event_flags_set_notify` | yes | _txe_event_flags_set_notify calls _tx_event_flags_set_notify at common/src/txe_event_flags_set_notify.c:99, common_smp/src/txe_event_flags_set_notify.c:99 |
| `call _txe_% _tx_%` | `_txe_mutex_create` → `_tx_mutex_create` | yes | _txe_mutex_create calls _tx_mutex_create at common/src/txe_mutex_create.c:216, common_smp/src/txe_mutex_create.c:216 |
| `call _txe_% _tx_%` | `_txe_mutex_delete` → `_tx_mutex_delete` | yes | _txe_mutex_delete calls _tx_mutex_delete at common/src/txe_mutex_delete.c:137, common_smp/src/txe_mutex_delete.c:137 |
| `call _txe_% _tx_%` | `_txe_mutex_get` → `_tx_mutex_get` | yes | _txe_mutex_get calls _tx_mutex_get at common/src/txe_mutex_get.c:163, common_smp/src/txe_mutex_get.c:163 |
| `call _txe_% _tx_%` | `_txe_mutex_info_get` → `_tx_mutex_info_get` | yes | _txe_mutex_info_get calls _tx_mutex_info_get at common/src/txe_mutex_info_get.c:108, common_smp/src/txe_mutex_info_get.c:108 |
| `call _txe_% _tx_%` | `_txe_mutex_prioritize` → `_tx_mutex_prioritize` | yes | _txe_mutex_prioritize calls _tx_mutex_prioritize at common/src/txe_mutex_prioritize.c:96, common_smp/src/txe_mutex_prioritize.c:96 |
| `call _txe_% _tx_%` | `_txe_mutex_put` → `_tx_mutex_put` | yes | _txe_mutex_put calls _tx_mutex_put at common/src/txe_mutex_put.c:119, common_smp/src/txe_mutex_put.c:119 |
| `call _txe_% _tx_%` | `_txe_queue_create` → `_tx_queue_create` | yes | _txe_queue_create calls _tx_queue_create at common/src/txe_queue_create.c:233, common_smp/src/txe_queue_create.c:233 |
| `call _txe_% _tx_%` | `_txe_queue_delete` → `_tx_queue_delete` | yes | _txe_queue_delete calls _tx_queue_delete at common/src/txe_queue_delete.c:137, common_smp/src/txe_queue_delete.c:137 |
| `call _txe_% _tx_%` | `_txe_queue_flush` → `_tx_queue_flush` | yes | _txe_queue_flush calls _tx_queue_flush at common/src/txe_queue_flush.c:97, common_smp/src/txe_queue_flush.c:97 |
| `call _txe_% _tx_%` | `_txe_queue_front_send` → `_tx_queue_front_send` | yes | _txe_queue_front_send calls _tx_queue_front_send at common/src/txe_queue_front_send.c:153, common_smp/src/txe_queue_front_send.c:153 |
| `call _txe_% _tx_%` | `_txe_queue_info_get` → `_tx_queue_info_get` | yes | _txe_queue_info_get calls _tx_queue_info_get at common/src/txe_queue_info_get.c:106, common_smp/src/txe_queue_info_get.c:106 |
| `call _txe_% _tx_%` | `_txe_queue_prioritize` → `_tx_queue_prioritize` | yes | _txe_queue_prioritize calls _tx_queue_prioritize at common/src/txe_queue_prioritize.c:93, common_smp/src/txe_queue_prioritize.c:93 |
| `call _txe_% _tx_%` | `_txe_queue_receive` → `_tx_queue_receive` | yes | _txe_queue_receive calls _tx_queue_receive at common/src/txe_queue_receive.c:155, common_smp/src/txe_queue_receive.c:155 |
| `call _txe_% _tx_%` | `_txe_queue_send` → `_tx_queue_send` | yes | _txe_queue_send calls _tx_queue_send at common/src/txe_queue_send.c:153, common_smp/src/txe_queue_send.c:153 |
| `call _txe_% _tx_%` | `_txe_queue_send_notify` → `_tx_queue_send_notify` | yes | _txe_queue_send_notify calls _tx_queue_send_notify at common/src/txe_queue_send_notify.c:98, common_smp/src/txe_queue_send_notify.c:98 |
| `call _txe_% _tx_%` | `_txe_semaphore_ceiling_put` → `_tx_semaphore_ceiling_put` | yes | _txe_semaphore_ceiling_put calls _tx_semaphore_ceiling_put at common/src/txe_semaphore_ceiling_put.c:108, common_smp/src/txe_semaphore_ceiling_put.c:108 |
| `call _txe_% _tx_%` | `_txe_semaphore_create` → `_tx_semaphore_create` | yes | _txe_semaphore_create calls _tx_semaphore_create at common/src/txe_semaphore_create.c:203, common_smp/src/txe_semaphore_create.c:203 |
| `call _txe_% _tx_%` | `_txe_semaphore_delete` → `_tx_semaphore_delete` | yes | _txe_semaphore_delete calls _tx_semaphore_delete at common/src/txe_semaphore_delete.c:138, common_smp/src/txe_semaphore_delete.c:138 |
| `call _txe_% _tx_%` | `_txe_semaphore_get` → `_tx_semaphore_get` | yes | _txe_semaphore_get calls _tx_semaphore_get at common/src/txe_semaphore_get.c:143, common_smp/src/txe_semaphore_get.c:143 |
| `call _txe_% _tx_%` | `_txe_semaphore_info_get` → `_tx_semaphore_info_get` | yes | _txe_semaphore_info_get calls _tx_semaphore_info_get at common/src/txe_semaphore_info_get.c:107, common_smp/src/txe_semaphore_info_get.c:107 |
| `call _txe_% _tx_%` | `_txe_semaphore_prioritize` → `_tx_semaphore_prioritize` | yes | _txe_semaphore_prioritize calls _tx_semaphore_prioritize at common/src/txe_semaphore_prioritize.c:96, common_smp/src/txe_semaphore_prioritize.c:96 |
| `call _txe_% _tx_%` | `_txe_semaphore_put` → `_tx_semaphore_put` | yes | _txe_semaphore_put calls _tx_semaphore_put at common/src/txe_semaphore_put.c:96, common_smp/src/txe_semaphore_put.c:96 |
| `call _txe_% _tx_%` | `_txe_semaphore_put_notify` → `_tx_semaphore_put_notify` | yes | _txe_semaphore_put_notify calls _tx_semaphore_put_notify at common/src/txe_semaphore_put_notify.c:99, common_smp/src/txe_semaphore_put_notify.c:99 |
| `call _txe_% _tx_%` | `_txe_thread_create` → `_tx_thread_create` | yes | _txe_thread_create calls _tx_thread_create at common/src/txe_thread_create.c:304, common_smp/src/txe_thread_create.c:304 |
| `call _txe_% _tx_%` | `_txe_thread_delete` → `_tx_thread_delete` | yes | _txe_thread_delete calls _tx_thread_delete at common/src/txe_thread_delete.c:105, common_smp/src/txe_thread_delete.c:105 |
| `call _txe_% _tx_%` | `_txe_thread_entry_exit_notify` → `_tx_thread_entry_exit_notify` | yes | _txe_thread_entry_exit_notify calls _tx_thread_entry_exit_notify at common/src/txe_thread_entry_exit_notify.c:99, common_smp/src/txe_thread_entry_exit_notify.c:99 |
| `call _txe_% _tx_%` | `_txe_thread_info_get` → `_tx_thread_info_get` | yes | _txe_thread_info_get calls _tx_thread_info_get at common/src/txe_thread_info_get.c:111, common_smp/src/txe_thread_info_get.c:111 |
| `call _txe_% _tx_%` | `_txe_thread_preemption_change` → `_tx_thread_preemption_change` | yes | _txe_thread_preemption_change calls _tx_thread_preemption_change at common/src/txe_thread_preemption_change.c:125, common_smp/src/txe_thread_preemption_change.c:125 |
| `call _txe_% _tx_%` | `_txe_thread_priority_change` → `_tx_thread_priority_change` | yes | _txe_thread_priority_change calls _tx_thread_priority_change at common/src/txe_thread_priority_change.c:126, common_smp/src/txe_thread_priority_change.c:126 |
| `call _txe_% _tx_%` | `_txe_thread_relinquish` → `_tx_thread_relinquish` | yes | _txe_thread_relinquish calls _tx_thread_relinquish at common/src/txe_thread_relinquish.c:89, common_smp/src/txe_thread_relinquish.c:89 |
| `call _txe_% _tx_%` | `_txe_thread_reset` → `_tx_thread_reset` | yes | _txe_thread_reset calls _tx_thread_reset at common/src/txe_thread_reset.c:131, common_smp/src/txe_thread_reset.c:131 |
| `call _txe_% _tx_%` | `_txe_thread_resume` → `_tx_thread_resume` | yes | _txe_thread_resume calls _tx_thread_resume at common/src/txe_thread_resume.c:96, common_smp/src/txe_thread_resume.c:96 |
| `call _txe_% _tx_%` | `_txe_thread_suspend` → `_tx_thread_suspend` | yes | _txe_thread_suspend calls _tx_thread_suspend at common/src/txe_thread_suspend.c:98, common_smp/src/txe_thread_suspend.c:98 |
| `call _txe_% _tx_%` | `_txe_thread_terminate` → `_tx_thread_terminate` | yes | _txe_thread_terminate calls _tx_thread_terminate at common/src/txe_thread_terminate.c:107, common_smp/src/txe_thread_terminate.c:107 |
| `call _txe_% _tx_%` | `_txe_thread_time_slice_change` → `_tx_thread_time_slice_change` | yes | _txe_thread_time_slice_change calls _tx_thread_time_slice_change at common/src/txe_thread_time_slice_change.c:117, common_smp/src/txe_thread_time_slice_change.c:117 |
| `call _txe_% _tx_%` | `_txe_thread_wait_abort` → `_tx_thread_wait_abort` | yes | _txe_thread_wait_abort calls _tx_thread_wait_abort at common/src/txe_thread_wait_abort.c:96, common_smp/src/txe_thread_wait_abort.c:96 |
| `call _txe_% _tx_%` | `_txe_timer_activate` → `_tx_timer_activate` | yes | _txe_timer_activate calls _tx_timer_activate at common/src/txe_timer_activate.c:96, common_smp/src/txe_timer_activate.c:96 |
| `call _txe_% _tx_%` | `_txe_timer_change` → `_tx_timer_change` | yes | _txe_timer_change calls _tx_timer_change at common/src/txe_timer_change.c:119, common_smp/src/txe_timer_change.c:119 |
| `call _txe_% _tx_%` | `_txe_timer_create` → `_tx_timer_create` | yes | _txe_timer_create calls _tx_timer_create at common/src/txe_timer_create.c:231, common_smp/src/txe_timer_create.c:231 |
| `call _txe_% _tx_%` | `_txe_timer_deactivate` → `_tx_timer_deactivate` | yes | _txe_timer_deactivate calls _tx_timer_deactivate at common/src/txe_timer_deactivate.c:97, common_smp/src/txe_timer_deactivate.c:97 |
| `call _txe_% _tx_%` | `_txe_timer_delete` → `_tx_timer_delete` | yes | _txe_timer_delete calls _tx_timer_delete at common/src/txe_timer_delete.c:134, common_smp/src/txe_timer_delete.c:134 |
| `call _txe_% _tx_%` | `_txe_timer_info_get` → `_tx_timer_info_get` | yes | _txe_timer_info_get calls _tx_timer_info_get at common/src/txe_timer_info_get.c:105, common_smp/src/txe_timer_info_get.c:105 |

## zephyr

| TYPE | bytes | condition | evidence |
| --- | --- | --- | --- |
| `k_timeout_t` | 8 | CONFIG_TIMEOUT_64BIT=y (Kconfig default); 4 bytes when n | include/zephyr/sys/clock.h:45-49 (k_ticks_t int64_t or uint32_t), :65-67 (struct { k_ticks_t ticks; }); kernel/Kconfig:850-852 (default y); vehicle build-O0/zephyr/.config:469 |
| `k_spinlock_key_t` | 4 | struct z_spinlock_key { int key; }, one word in every configuration | include/zephyr/spinlock.h:130 (typedef struct z_spinlock_key k_spinlock_key_t), :34-36 (struct z_spinlock_key { int key; }); the DWARF placement unwraps it to its one int member |

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `z_impl_k_yield` (scheduler) | `(none)` | kernel/sched.c:1074 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sleep` (scheduler) | `timeout:k_timeout_t` | kernel/sched.c:1138 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_usleep` (scheduler) | `us:w` | kernel/sched.c:1164 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_busy_wait` (scheduler) | `usec_to_wait:w` | kernel/busy_wait.c:12 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_wakeup` (scheduler) | `thread:p` | kernel/sched.c:1188 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sched_lock` (scheduler) | `(none)` | kernel/sched.c:758 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sched_unlock` (scheduler) | `(none)` | kernel/sched.c:775 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_reschedule` (scheduler) | `(none)` | kernel/sched.c:1049 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sched_time_slice_set` (scheduler) | `slice:w prio:w` | kernel/timeslicing.c:80 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_time_slice_set` (scheduler) | `thread:p thread_slice_ticks:w expired:p data:p` | kernel/timeslicing.c:90 | source only |
| `z_impl_k_is_preempt_thread` (scheduler) | `(none)` | kernel/thread.c:111 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_can_yield` (scheduler) | `(none)` | kernel/sched.c:1068 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_is_in_isr` (scheduler) | `(none)` | kernel/thread.c:76 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_uptime_ticks` (scheduler) | `(none)` | kernel/timeout.c:300 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_clock_tick_get` (scheduler) | `(none)` | kernel/timeout.c:281 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_clock_tick_get_32` (scheduler) | `(none)` | kernel/timeout.c:291 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_clock_cycle_get_32` (scheduler) | `(none)` | drivers/timer/cortex_m_systick.c:438 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_join` (thread) | `thread:p timeout:k_timeout_t` | kernel/sched.c:1373 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_suspend` (thread) | `thread:p` | kernel/sched.c:443 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_resume` (thread) | `thread:p` | kernel/sched.c:484 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_priority_set` (thread) | `thread:p prio:w` | kernel/sched.c:959 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_priority_get` (thread) | `thread:p` | kernel/thread.c:124 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_abort` (thread) | `thread:p` | arch/arm/core/cortex_m/thread_abort.c:25 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sched_current_thread_query` (thread) | `(none)` | kernel/sched.c:1213 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_name_set` (thread) | `thread:p str:p` | kernel/thread.c:138 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_name_copy` (thread) | `thread:p buf:p size:w` | kernel/thread.c:203 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_name_get` (thread) | `thread:p` | kernel/thread.c:193 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_state_str` (thread) | `thread_id:p buf:p buf_size:w` | kernel/thread.c:226 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_custom_data_set` (thread) | `value:p` | kernel/thread.c:83 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_custom_data_get` (thread) | `(none)` | kernel/thread.c:96 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_stack_alloc` (thread) | `size:w flags:w` | kernel/dynamic.c:75 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_stack_free` (thread) | `stack:p` | kernel/dynamic.c:116 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_stack_space_get` (thread) | `thread:p unused_ptr:p` | kernel/thread.c:925 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_deadline_set` (thread) | `tid:p deadline:w` | kernel/sched.c:1013 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_absolute_deadline_set` (thread) | `tid:p deadline:w` | kernel/sched.c:992 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_runtime_stats_get` (thread) | `thread:p stats:p` | kernel/thread.c:1015 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_runtime_stats_all_get` (thread) | `stats:p` | kernel/thread.c:1031 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_runtime_stats_cpu_get` (thread) | `cpu:w stats:p` | kernel/thread.c:1065 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_runtime_stats_enable` (thread) | `thread:p` | kernel/usage.c:227 | source only |
| `k_thread_runtime_stats_disable` (thread) | `thread:p` | kernel/usage.c:248 | source only |
| `k_sys_runtime_stats_enable` (thread) | `(none)` | kernel/usage.c:277 | source only |
| `k_sys_runtime_stats_disable` (thread) | `(none)` | kernel/usage.c:310 | source only |
| `k_thread_cpu_mask_clear` (thread) | `thread:p` | kernel/cpu_mask.c:47 | source only |
| `k_thread_cpu_mask_enable_all` (thread) | `thread:p` | kernel/cpu_mask.c:52 | source only |
| `k_thread_cpu_mask_enable` (thread) | `thread:p cpu:w` | kernel/cpu_mask.c:57 | source only |
| `k_thread_cpu_mask_disable` (thread) | `thread:p cpu:w` | kernel/cpu_mask.c:62 | source only |
| `k_thread_cpu_pin` (thread) | `thread:p cpu:w` | kernel/cpu_mask.c:67 | source only |
| `z_impl_k_float_enable` (thread) | `thread:p options:w` | kernel/float.c:21 | zephyr-vehicle-lto-O2 |
| `z_impl_k_float_disable` (thread) | `thread:p` | kernel/float.c:11 | zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_timeout_remaining_ticks` (thread) | `thread:p` | include/zephyr/kernel.h:789 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_timeout_expires_ticks` (thread) | `thread:p` | include/zephyr/kernel.h:774 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sem_init` (semaphore) | `sem:p initial_count:w limit:w` | kernel/sem.c:45 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sem_take` (semaphore) | `sem:p timeout:k_timeout_t` | kernel/sem.c:132 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sem_give` (semaphore) | `sem:p` | kernel/sem.c:95 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_sem_reset` (semaphore) | `sem:p` | kernel/sem.c:166 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_sem_init` (semaphore) | `sem:p initial_count:w limit:w` | lib/os/sem.c:47 | source only |
| `sys_sem_take` (semaphore) | `sem:p timeout:k_timeout_t` | lib/os/sem.c:82 | source only |
| `sys_sem_give` (semaphore) | `sem:p` | lib/os/sem.c:61 | source only |
| `sys_sem_count_get` (semaphore) | `sem:p` | lib/os/sem.c:101 | source only |
| `z_impl_k_sem_count_get` (semaphore) | `sem:p` | include/zephyr/kernel.h:3548 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_mutex_init` (mutex) | `mutex:p` | kernel/mutex.c:55 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_mutex_lock` (mutex) | `mutex:p timeout:k_timeout_t` | kernel/mutex.c:105 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_mutex_unlock` (mutex) | `mutex:p` | kernel/mutex.c:211 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_z_sys_mutex_kernel_lock` (mutex) | `mutex:p timeout:k_timeout_t` | lib/os/mutex.c:33 | source only |
| `z_impl_z_sys_mutex_kernel_unlock` (mutex) | `mutex:p` | lib/os/mutex.c:55 | source only |
| `z_impl_k_condvar_init` (condvar) | `condvar:p` | kernel/condvar.c:21 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_condvar_signal` (condvar) | `condvar:p` | kernel/condvar.c:44 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_condvar_broadcast` (condvar) | `condvar:p` | kernel/condvar.c:76 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_condvar_wait` (condvar) | `condvar:p mutex:p timeout:k_timeout_t` | kernel/condvar.c:114 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_msgq_init` (queue) | `msgq:p buffer:p msg_size:w max_msgs:w` | kernel/msg_q.c:43 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_alloc_init` (queue) | `msgq:p msg_size:w max_msgs:w` | kernel/msg_q.c:69 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_msgq_cleanup` (queue) | `msgq:p` | kernel/msg_q.c:106 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_put` (queue) | `msgq:p data:p timeout:k_timeout_t` | kernel/msg_q.c:225 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_put_front` (queue) | `msgq:p data:p` | kernel/msg_q.c:230 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_get` (queue) | `msgq:p data:p timeout:k_timeout_t` | kernel/msg_q.c:274 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_peek` (queue) | `msgq:p data:p` | kernel/msg_q.c:355 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_peek_at` (queue) | `msgq:p data:p idx:w` | kernel/msg_q.c:389 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_purge` (queue) | `msgq:p` | kernel/msg_q.c:435 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_get_attrs` (queue) | `msgq:p attrs:p` | kernel/msg_q.c:256 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_init` (queue) | `queue:p` | kernel/queue.c:58 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_append` (queue) | `queue:p data:p` | kernel/queue.c:197 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_prepend` (queue) | `queue:p data:p` | kernel/queue.c:206 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_insert` (queue) | `queue:p prev:p data:p` | kernel/queue.c:188 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_append_list` (queue) | `queue:p head:p tail:p` | kernel/queue.c:257 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_merge_slist` (queue) | `queue:p list:p` | kernel/queue.c:300 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_remove` (queue) | `queue:p data:p` | kernel/queue.c:372 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_queue_unique_append` (queue) | `queue:p data:p` | kernel/queue.c:383 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_alloc_append` (queue) | `queue:p data:p` | kernel/queue.c:215 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_alloc_prepend` (queue) | `queue:p data:p` | kernel/queue.c:236 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_get` (queue) | `queue:p timeout:k_timeout_t` | kernel/queue.c:335 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_peek_head` (queue) | `queue:p` | kernel/queue.c:404 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_peek_tail` (queue) | `queue:p` | kernel/queue.c:413 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_cancel_wait` (queue) | `queue:p` | kernel/queue.c:99 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_stack_init` (queue) | `stack:p buffer:p num_entries:w` | kernel/stack.c:27 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_stack_alloc_init` (queue) | `stack:p num_entries:w` | kernel/stack.c:44 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_stack_cleanup` (queue) | `stack:p` | kernel/stack.c:80 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_stack_push` (queue) | `stack:p data:w` | kernel/stack.c:101 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_stack_pop` (queue) | `stack:p data:p timeout:k_timeout_t` | kernel/stack.c:148 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_pipe_init` (queue) | `pipe:p buffer:p buffer_size:w` | kernel/pipe.c:67 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_pipe_write` (queue) | `pipe:p data:p len:w timeout:k_timeout_t` | kernel/pipe.c:147 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_pipe_read` (queue) | `pipe:p data:p len:w timeout:k_timeout_t` | kernel/pipe.c:220 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_pipe_reset` (queue) | `pipe:p` | kernel/pipe.c:273 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_pipe_close` (queue) | `pipe:p` | kernel/pipe.c:287 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mbox_init` (queue) | `mbox:p` | kernel/mailbox.c:87 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mbox_put` (queue) | `mbox:p tx_msg:p timeout:k_timeout_t` | kernel/mailbox.c:295 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mbox_async_put` (queue) | `mbox:p tx_msg:p sem:p` | kernel/mailbox.c:311 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mbox_get` (queue) | `mbox:p rx_msg:p buffer:p timeout:k_timeout_t` | kernel/mailbox.c:382 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mbox_data_get` (queue) | `rx_msg:p buffer:p` | kernel/mailbox.c:335 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_num_free_get` (queue) | `msgq:p` | include/zephyr/kernel.h:5178 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_msgq_num_used_get` (queue) | `msgq:p` | include/zephyr/kernel.h:5194 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_queue_is_empty` (queue) | `queue:p` | include/zephyr/kernel.h:2313 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_init` (event) | `event:p` | kernel/events.c:54 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_post` (event) | `event:p events:w` | kernel/events.c:201 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_set` (event) | `event:p events:w` | kernel/events.c:215 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_set_masked` (event) | `event:p events:w events_mask:w` | kernel/events.c:229 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_clear` (event) | `event:p events:w` | kernel/events.c:245 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_wait` (event) | `event:p events:w reset:w timeout:k_timeout_t` | kernel/events.c:328 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_wait_all` (event) | `event:p events:w reset:w timeout:k_timeout_t` | kernel/events.c:348 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_wait_safe` (event) | `event:p events:w reset:w timeout:k_timeout_t` | kernel/events.c:367 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_event_wait_all_safe` (event) | `event:p events:w reset:w timeout:k_timeout_t` | kernel/events.c:386 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_poll_event_init` (poll) | `event:p type:w mode:w obj:p` | kernel/poll.c:43 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_poll` (poll) | `events:p num_events:w timeout:k_timeout_t` | kernel/poll.c:283 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_poll_signal_init` (poll) | `sig:p` | kernel/poll.c:475 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_poll_signal_reset` (poll) | `sig:p` | kernel/poll.c:494 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_poll_signal_check` (poll) | `sig:p signaled:p result:p` | kernel/poll.c:501 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_poll_signal_raise` (poll) | `sig:p result:w` | kernel/poll.c:522 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_timer_init` (timer) | `timer:p expiry_fn:p stop_fn:p` | kernel/timer.c:113 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_start` (timer) | `timer:p duration:k_timeout_t period:k_timeout_t` | kernel/timer.c:139 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_stop` (timer) | `timer:p` | kernel/timer.c:199 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_status_get` (timer) | `timer:p` | kernel/timer.c:232 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_status_sync` (timer) | `timer:p` | kernel/timer.c:252 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_init` (timer) | `work:p handler:p` | kernel/work.c:153 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_busy_get` (timer) | `work:p` | kernel/work.c:169 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_submit` (timer) | `work:p` | kernel/work.c:414 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_submit_to_queue` (timer) | `queue:p work:p` | kernel/work.c:393 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_flush` (timer) | `work:p sync:p` | kernel/work.c:458 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_cancel` (timer) | `work:p` | kernel/work.c:553 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_cancel_sync` (timer) | `work:p sync:p` | kernel/work.c:570 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_init_delayable` (timer) | `dwork:p handler:p` | kernel/work.c:989 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_delayable_busy_get` (timer) | `dwork:p` | kernel/work.c:1011 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_schedule` (timer) | `dwork:p delay:k_timeout_t` | kernel/work.c:1136 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_schedule_for_queue` (timer) | `queue:p dwork:p delay:k_timeout_t` | kernel/work.c:1112 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_reschedule` (timer) | `dwork:p delay:k_timeout_t` | kernel/work.c:1171 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_reschedule_for_queue` (timer) | `queue:p dwork:p delay:k_timeout_t` | kernel/work.c:1147 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_flush_delayable` (timer) | `dwork:p sync:p` | kernel/work.c:1230 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_cancel_delayable` (timer) | `dwork:p` | kernel/work.c:1182 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_cancel_delayable_sync` (timer) | `dwork:p sync:p` | kernel/work.c:1198 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_queue_init` (timer) | `queue:p` | kernel/work.c:771 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_queue_start` (timer) | `queue:p stack:p stack_size:w prio:w cfg:p` | kernel/work.c:812 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_queue_drain` (timer) | `queue:p plug:w` | kernel/work.c:866 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_queue_unplug` (timer) | `queue:p` | kernel/work.c:898 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_queue_stop` (timer) | `queue:p timeout:k_timeout_t` | kernel/work.c:918 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_poll_init` (timer) | `work:p handler:p` | kernel/poll.c:648 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_poll_submit` (timer) | `work:p events:p num_events:w timeout:k_timeout_t` | kernel/poll.c:774 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_poll_submit_to_queue` (timer) | `work_q:p work:p events:p num_events:w timeout:k_timeout_t` | kernel/poll.c:661 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_poll_cancel` (timer) | `work:p` | kernel/poll.c:789 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_user_queue_start` (timer) | `work_q:p stack:p stack_size:w prio:w name:p` | lib/os/user_work.c:42 | source only |
| `k_p4wq_init` (timer) | `queue:p` | lib/os/p4wq.c:133 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_p4wq_add_thread` (timer) | `queue:p thread:p stack:p stack_size:w` | lib/os/p4wq.c:141 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_p4wq_submit` (timer) | `queue:p item:p` | lib/os/p4wq.c:227 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_p4wq_cancel` (timer) | `queue:p item:p` | lib/os/p4wq.c:304 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_p4wq_wait` (timer) | `work:p timeout:k_timeout_t` | lib/os/p4wq.c:124 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `task_wdt_init` (timer) | `hw_wdt:p` | subsys/task_wdt/task_wdt.c:129 | source only |
| `task_wdt_add` (timer) | `reload_period:w callback:p user_data:p` | subsys/task_wdt/task_wdt.c:160 | source only |
| `task_wdt_delete` (timer) | `channel_id:w` | subsys/task_wdt/task_wdt.c:209 | source only |
| `task_wdt_feed` (timer) | `channel_id:w` | subsys/task_wdt/task_wdt.c:226 | source only |
| `task_wdt_suspend` (timer) | `(none)` | subsys/task_wdt/task_wdt.c:255 | source only |
| `task_wdt_resume` (timer) | `(none)` | subsys/task_wdt/task_wdt.c:287 | source only |
| `z_impl_k_timer_remaining_ticks` (timer) | `timer:p` | include/zephyr/kernel.h:1879 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_expires_ticks` (timer) | `timer:p` | include/zephyr/kernel.h:1861 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_user_data_set` (timer) | `timer:p user_data:p` | include/zephyr/kernel.h:1919 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_timer_user_data_get` (timer) | `timer:p` | include/zephyr/kernel.h:1934 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_is_pending` (timer) | `work:p` | include/zephyr/kernel.h:4521 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_delayable_is_pending` (timer) | `dwork:p` | include/zephyr/kernel.h:4532 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_delayable_remaining_get` (timer) | `dwork:p` | include/zephyr/kernel.h:4544 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_work_delayable_expires_get` (timer) | `dwork:p` | include/zephyr/kernel.h:4538 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_init` (memory) | `slab:p buffer:p block_size:w num_blocks:w` | kernel/mem_slab.c:172 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_alloc` (memory) | `slab:p mem:p timeout:k_timeout_t` | kernel/mem_slab.c:222 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_free` (memory) | `slab:p mem:p` | kernel/mem_slab.c:271 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_runtime_stats_get` (memory) | `slab:p stats:p` | kernel/mem_slab.c:303 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_runtime_stats_reset_max` (memory) | `slab:p` | kernel/mem_slab.c:327 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_mem_blocks_alloc` (memory) | `mem_block:p count:w out_blocks:p` | lib/mem_blocks/mem_blocks.c:126 | source only |
| `sys_mem_blocks_free` (memory) | `mem_block:p count:w in_blocks:p` | lib/mem_blocks/mem_blocks.c:252 | source only |
| `k_heap_init` (memory) | `heap:p mem:p bytes:w` | kernel/kheap.c:26 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_alloc` (memory) | `heap:p bytes:w timeout:k_timeout_t` | kernel/kheap.c:119 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_aligned_alloc` (memory) | `heap:p align:w bytes:w timeout:k_timeout_t` | kernel/kheap.c:131 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_calloc` (memory) | `heap:p num:w size:w timeout:k_timeout_t` | kernel/kheap.c:157 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_realloc` (memory) | `heap:p ptr:p bytes:w timeout:k_timeout_t` | kernel/kheap.c:176 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_free` (memory) | `heap:p mem:p` | kernel/kheap.c:206 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_heap_array_get` (memory) | `heap:p` | kernel/kheap.c:15 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_malloc` (memory) | `size:w` | kernel/mempool.c:91 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_calloc` (memory) | `nmemb:w size:w` | kernel/mempool.c:102 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_aligned_alloc` (memory) | `align:w size:w` | kernel/mempool.c:80 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_realloc` (memory) | `ptr:p size:w` | kernel/mempool.c:125 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_free` (memory) | `ptr:p` | kernel/mempool.c:58 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_system_pool_assign` (memory) | `thread:p` | kernel/mempool.c:167 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_heap_init` (memory) | `heap:p mem:p bytes:w` | lib/heap/heap.c:525 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_heap_alloc` (memory) | `heap:p bytes:w` | lib/heap/heap.c:263 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_heap_aligned_alloc` (memory) | `heap:p align:w bytes:w` | lib/heap/heap.c:309 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_heap_realloc` (memory) | `heap:p ptr:p bytes:w` | lib/heap/heap.c:464 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `sys_heap_free` (memory) | `heap:p mem:p` | lib/heap/heap.c:163 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_heap_assign` (memory) | `thread:p heap:p` | include/zephyr/kernel.h:506 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_num_used_get` (memory) | `slab:p` | include/zephyr/kernel.h:5717 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_num_free_get` (memory) | `slab:p` | include/zephyr/kernel.h:5756 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mem_slab_max_used_get` (memory) | `slab:p` | include/zephyr/kernel.h:5734 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_futex_wait` (futex) | `futex:p expected:w timeout:k_timeout_t` | kernel/futex.c:69 | source only |
| `z_impl_k_futex_wake` (futex) | `futex:p wake_all:w` | kernel/futex.c:27 | source only |
| `k_mem_domain_init` (userspace) | `domain:p num_parts:w parts:p` | kernel/mem_domain.c:88 | source only |
| `k_mem_domain_add_partition` (userspace) | `domain:p part:p` | kernel/mem_domain.c:162 | source only |
| `k_mem_domain_remove_partition` (userspace) | `domain:p part:p` | kernel/mem_domain.c:215 | source only |
| `k_mem_domain_add_thread` (userspace) | `domain:p thread:p` | kernel/mem_domain.c:333 | source only |
| `z_impl_k_object_alloc` (userspace) | `otype:w` | kernel/userspace.c:450 | source only |
| `z_impl_k_object_release` (userspace) | `object:p` | kernel/userspace.c:741 | source only |
| `z_impl_k_object_access_grant` (userspace) | `object:p thread:p` | kernel/userspace.c:723 | source only |
| `k_fatal_halt` (fatal) | `reason:w` | kernel/fatal.c:79 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_create` (ENTRY only) | `new_thread:p stack:p stack_size:w entry:p p1:p p2:p p3:p prio:w options:w delay:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:59; `__syscall` at include/zephyr/kernel.h:444 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_impl_k_thread_create` (ENTRY only) | `new_thread:p stack:p stack_size:w entry:p p1:p p2:p p3:p prio:w options:w delay:k_timeout_t` | kernel/thread.c:720 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_setup_new_thread` (ENTRY only) | `new_thread:p stack:p stack_size:w entry:p p1:p p2:p p3:p prio:w options:w name:p` | kernel/thread.c:573 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `pthread_create` (ENTRY only) | `th:p _attr:p threadroutine:p arg:p` | lib/posix/options/pthread.c:588 | source only |
| `osThreadNew` (ENTRY only) | `threadfunc:p arg:p attr:p` | subsys/portability/cmsis_rtos_v2/thread.c:102 | source only |
| `k_yield` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:175; `__syscall` at include/zephyr/kernel.h:661 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sleep` (layer helper) | `timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:126; `__syscall` at include/zephyr/kernel.h:587 | source only |
| `k_usleep` (layer helper) | `us:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:142; `__syscall` at include/zephyr/kernel.h:621 | source only |
| `k_busy_wait` (layer helper) | `usec_to_wait:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:158; `__syscall` at include/zephyr/kernel.h:639 | source only |
| `k_wakeup` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:191; `__syscall` at include/zephyr/kernel.h:672 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_reschedule` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:346; `__syscall` at include/zephyr/kernel.h:1073 | source only |
| `k_is_preempt_thread` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:396; `__syscall` at include/zephyr/kernel.h:1304 | source only |
| `k_uptime_ticks` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:616; `__syscall` at include/zephyr/kernel.h:1956 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_join` (layer helper) | `thread:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:109; `__syscall` at include/zephyr/kernel.h:572 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_suspend` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:362; `__syscall` at include/zephyr/kernel.h:1166 | source only |
| `k_thread_resume` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:379; `__syscall` at include/zephyr/kernel.h:1179 | source only |
| `k_thread_priority_set` (layer helper) | `thread:p prio:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:292; `__syscall` at include/zephyr/kernel.h:975 | source only |
| `k_thread_priority_get` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:276; `__syscall` at include/zephyr/kernel.h:948 | source only |
| `k_thread_abort` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:223; `__syscall` at include/zephyr/kernel.h:758 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sched_current_thread_query` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:208; `__syscall` at include/zephyr/kernel.h:688 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_name_set` (layer helper) | `thread:p str:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:443; `__syscall` at include/zephyr/kernel.h:1387 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_thread_name_copy` (layer helper) | `thread:p buf:p size:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:460; `__syscall` at include/zephyr/kernel.h:1410 | source only |
| `k_thread_custom_data_set` (layer helper) | `value:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:411; `__syscall` at include/zephyr/kernel.h:1363 | source only |
| `k_thread_custom_data_get` (layer helper) | `(none)` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:428; `__syscall` at include/zephyr/kernel.h:1372 | source only |
| `k_thread_stack_alloc` (layer helper) | `size:w flags:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:26; `__syscall` at include/zephyr/kernel.h:377 | source only |
| `k_thread_stack_free` (layer helper) | `stack:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:43; `__syscall` at include/zephyr/kernel.h:391 | source only |
| `k_thread_stack_space_get` (layer helper) | `thread:p unused_ptr:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:92; `__syscall` at include/zephyr/kernel.h:533 | source only |
| `k_thread_deadline_set` (layer helper) | `thread:p deadline:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:310; `__syscall` at include/zephyr/kernel.h:1010 | source only |
| `k_thread_absolute_deadline_set` (layer helper) | `thread:p deadline:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:328; `__syscall` at include/zephyr/kernel.h:1052 | source only |
| `k_float_enable` (layer helper) | `thread:p options:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1601; `__syscall` at include/zephyr/kernel.h:6613 | source only |
| `k_float_disable` (layer helper) | `thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1585; `__syscall` at include/zephyr/kernel.h:6573 | source only |
| `k_sem_init` (layer helper) | `sem:p initial_count:w limit:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1130; `__syscall` at include/zephyr/kernel.h:3488 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sem_take` (layer helper) | `sem:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1148; `__syscall` at include/zephyr/kernel.h:3509 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sem_give` (layer helper) | `sem:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1165; `__syscall` at include/zephyr/kernel.h:3521 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_sem_reset` (layer helper) | `sem:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1182; `__syscall` at include/zephyr/kernel.h:3532 | source only |
| `k_mutex_init` (layer helper) | `mutex:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1015; `__syscall` at include/zephyr/kernel.h:3283 | source only |
| `k_mutex_lock` (layer helper) | `mutex:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1031; `__syscall` at include/zephyr/kernel.h:3307 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_mutex_unlock` (layer helper) | `mutex:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1048; `__syscall` at include/zephyr/kernel.h:3329 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_condvar_init` (layer helper) | `condvar:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1064; `__syscall` at include/zephyr/kernel.h:3361 | source only |
| `k_condvar_signal` (layer helper) | `condvar:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1080; `__syscall` at include/zephyr/kernel.h:3369 | source only |
| `k_condvar_broadcast` (layer helper) | `condvar:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1096; `__syscall` at include/zephyr/kernel.h:3378 | source only |
| `k_condvar_wait` (layer helper) | `condvar:p mutex:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1112; `__syscall` at include/zephyr/kernel.h:3397 | source only |
| `k_msgq_alloc_init` (layer helper) | `msgq:p msg_size:w max_msgs:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1215; `__syscall` at include/zephyr/kernel.h:5024 | source only |
| `k_msgq_put` (layer helper) | `msgq:p data:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1233; `__syscall` at include/zephyr/kernel.h:5059 | source only |
| `k_msgq_put_front` (layer helper) | `msgq:p data:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1251; `__syscall` at include/zephyr/kernel.h:5085 | source only |
| `k_msgq_get` (layer helper) | `msgq:p data:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1268; `__syscall` at include/zephyr/kernel.h:5107 | source only |
| `k_msgq_peek` (layer helper) | `msgq:p data:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1286; `__syscall` at include/zephyr/kernel.h:5123 | source only |
| `k_msgq_peek_at` (layer helper) | `msgq:p data:p idx:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1303; `__syscall` at include/zephyr/kernel.h:5141 | source only |
| `k_msgq_purge` (layer helper) | `msgq:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1321; `__syscall` at include/zephyr/kernel.h:5152 | source only |
| `k_msgq_get_attrs` (layer helper) | `msgq:p attrs:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1354; `__syscall` at include/zephyr/kernel.h:5174 | source only |
| `k_queue_init` (layer helper) | `queue:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:633; `__syscall` at include/zephyr/kernel.h:2112 | source only |
| `k_queue_alloc_append` (layer helper) | `queue:p data:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:667; `__syscall` at include/zephyr/kernel.h:2159 | source only |
| `k_queue_alloc_prepend` (layer helper) | `queue:p data:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:684; `__syscall` at include/zephyr/kernel.h:2191 | source only |
| `k_queue_get` (layer helper) | `queue:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:701; `__syscall` at include/zephyr/kernel.h:2262 | source only |
| `k_queue_peek_head` (layer helper) | `queue:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:734; `__syscall` at include/zephyr/kernel.h:2327 | source only |
| `k_queue_peek_tail` (layer helper) | `queue:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:750; `__syscall` at include/zephyr/kernel.h:2338 | source only |
| `k_queue_cancel_wait` (layer helper) | `queue:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:650; `__syscall` at include/zephyr/kernel.h:2127 | source only |
| `k_stack_alloc_init` (layer helper) | `stack:p num_entries:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:963; `__syscall` at include/zephyr/kernel.h:3128 | source only |
| `k_stack_push` (layer helper) | `stack:p data:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:980; `__syscall` at include/zephyr/kernel.h:3157 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_stack_pop` (layer helper) | `stack:p data:p timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:997; `__syscall` at include/zephyr/kernel.h:3179 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_pipe_init` (layer helper) | `pipe:p buffer:p buffer_size:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1388; `__syscall` at include/zephyr/kernel.h:5372 | source only |
| `k_pipe_write` (layer helper) | `pipe:p data:p len:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1407; `__syscall` at include/zephyr/kernel.h:5446 | source only |
| `k_pipe_read` (layer helper) | `pipe:p data:p len:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1426; `__syscall` at include/zephyr/kernel.h:5464 | source only |
| `k_pipe_reset` (layer helper) | `pipe:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1445; `__syscall` at include/zephyr/kernel.h:5476 | source only |
| `k_pipe_close` (layer helper) | `pipe:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1462; `__syscall` at include/zephyr/kernel.h:5486 | source only |
| `k_event_init` (layer helper) | `event:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:801; `__syscall` at include/zephyr/kernel.h:2491 | source only |
| `k_event_post` (layer helper) | `event:p events:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:818; `__syscall` at include/zephyr/kernel.h:2510 | source only |
| `k_event_set` (layer helper) | `event:p events:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:835; `__syscall` at include/zephyr/kernel.h:2529 | source only |
| `k_event_set_masked` (layer helper) | `event:p events:w events_mask:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:852; `__syscall` at include/zephyr/kernel.h:2547 | source only |
| `k_event_clear` (layer helper) | `event:p events:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:870; `__syscall` at include/zephyr/kernel.h:2562 | source only |
| `k_event_wait` (layer helper) | `event:p events:w reset:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:887; `__syscall` at include/zephyr/kernel.h:2588 | source only |
| `k_event_wait_all` (layer helper) | `event:p events:w reset:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:906; `__syscall` at include/zephyr/kernel.h:2615 | source only |
| `k_event_wait_safe` (layer helper) | `event:p events:w reset:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:925; `__syscall` at include/zephyr/kernel.h:2637 | source only |
| `k_event_wait_all_safe` (layer helper) | `event:p events:w reset:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:944; `__syscall` at include/zephyr/kernel.h:2659 | source only |
| `k_poll` (layer helper) | `events:p num_events:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1479; `__syscall` at include/zephyr/kernel.h:6358 | source only |
| `k_poll_signal_init` (layer helper) | `sig:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1497; `__syscall` at include/zephyr/kernel.h:6369 | source only |
| `k_poll_signal_reset` (layer helper) | `sig:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1514; `__syscall` at include/zephyr/kernel.h:6376 | source only |
| `k_poll_signal_check` (layer helper) | `sig:p signaled:p result:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1531; `__syscall` at include/zephyr/kernel.h:6388 | source only |
| `k_poll_signal_raise` (layer helper) | `sig:p result:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1550; `__syscall` at include/zephyr/kernel.h:6415 | source only |
| `k_timer_start` (layer helper) | `timer:p duration:k_timeout_t period:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:478; `__syscall` at include/zephyr/kernel.h:1793 | source only |
| `k_timer_stop` (layer helper) | `timer:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:497; `__syscall` at include/zephyr/kernel.h:1812 | source only |
| `k_timer_status_get` (layer helper) | `timer:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:514; `__syscall` at include/zephyr/kernel.h:1826 | source only |
| `k_timer_status_sync` (layer helper) | `timer:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:530; `__syscall` at include/zephyr/kernel.h:1845 | source only |
| `k_futex_wait` (layer helper) | `futex:p expected:w timeout:k_timeout_t` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:766; `__syscall` at include/zephyr/kernel.h:2411 | source only |
| `k_futex_wake` (layer helper) | `futex:p wake_all:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:784; `__syscall` at include/zephyr/kernel.h:2428 | source only |
| `k_object_alloc` (layer helper) | `otype:w` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:75; `__syscall` at include/zephyr/sys/kobject.h:217 | source only |
| `k_object_release` (layer helper) | `object:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:51; `__syscall` at include/zephyr/sys/kobject.h:116 | source only |
| `k_object_access_grant` (layer helper) | `object:p thread:p` | vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:26; `__syscall` at include/zephyr/sys/kobject.h:92 | source only |
| `put_msg_in_queue` (layer helper) | `msgq:p data:p timeout:k_timeout_t put_at_back:w` | kernel/msg_q.c:126 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `thread_schedule_new` (layer helper) | `thread:p delay:k_timeout_t` | kernel/include/kthread.h:51 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_tick_sleep` (layer helper) | `timeout:k_timeout_t` | kernel/sched.c:1096 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `k_event_wait_internal` (layer helper) | `event:p events:w options:w timeout:k_timeout_t` | kernel/events.c:259 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `mbox_message_put` (layer helper) | `mbox:p tx_msg:p timeout:k_timeout_t` | kernel/mailbox.c:210 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_heap_alloc_helper` (layer helper) | `heap:p align:w bytes:w timeout:k_timeout_t sys_heap_allocator:p` | kernel/kheap.c:79 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `schedule_for_queue_locked` (layer helper) | `queuep:p dwork:p delay:k_timeout_t` | kernel/work.c:1045 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `z_pend_curr` (layer helper) | `lock:p key:k_spinlock_key_t wait_q:p timeout:k_timeout_t` | kernel/sched.c:609 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `pend_locked` (layer helper) | `thread:p wait_q:p timeout:k_timeout_t` | kernel/sched.c:542 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |
| `add_thread_timeout` (layer helper) | `thread:p timeout:k_timeout_t` | kernel/sched.c:535 | zephyr-vehicle-O0, zephyr-vehicle-O2, zephyr-vehicle-lto-O2 |

Services without an API row:

| symbol | reason | definition |
| --- | --- | --- |
| `sys_timepoint_calc` | aggregate return | kernel/timeout.c:313 |
| `sys_timepoint_timeout` | aggregate return | kernel/timeout.c:334 |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `call k_% z_impl_k_%` | `k_busy_wait` → `z_impl_k_busy_wait` | yes | k_busy_wait calls z_impl_k_busy_wait at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:168 |
| `call k_% z_impl_k_%` | `k_condvar_broadcast` → `z_impl_k_condvar_broadcast` | yes | k_condvar_broadcast calls z_impl_k_condvar_broadcast at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1105 |
| `call k_% z_impl_k_%` | `k_condvar_init` → `z_impl_k_condvar_init` | yes | k_condvar_init calls z_impl_k_condvar_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1073 |
| `call k_% z_impl_k_%` | `k_condvar_signal` → `z_impl_k_condvar_signal` | yes | k_condvar_signal calls z_impl_k_condvar_signal at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1089 |
| `call k_% z_impl_k_%` | `k_condvar_wait` → `z_impl_k_condvar_wait` | yes | k_condvar_wait calls z_impl_k_condvar_wait at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1123 |
| `call k_% z_impl_k_%` | `k_event_clear` → `z_impl_k_event_clear` | yes | k_event_clear calls z_impl_k_event_clear at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:880 |
| `call k_% z_impl_k_%` | `k_event_init` → `z_impl_k_event_init` | yes | k_event_init calls z_impl_k_event_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:811 |
| `call k_% z_impl_k_%` | `k_event_post` → `z_impl_k_event_post` | yes | k_event_post calls z_impl_k_event_post at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:828 |
| `call k_% z_impl_k_%` | `k_event_set` → `z_impl_k_event_set` | yes | k_event_set calls z_impl_k_event_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:845 |
| `call k_% z_impl_k_%` | `k_event_set_masked` → `z_impl_k_event_set_masked` | yes | k_event_set_masked calls z_impl_k_event_set_masked at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:863 |
| `call k_% z_impl_k_%` | `k_event_wait` → `z_impl_k_event_wait` | yes | k_event_wait calls z_impl_k_event_wait at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:899 |
| `call k_% z_impl_k_%` | `k_event_wait_all` → `z_impl_k_event_wait_all` | yes | k_event_wait_all calls z_impl_k_event_wait_all at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:918 |
| `call k_% z_impl_k_%` | `k_event_wait_all_safe` → `z_impl_k_event_wait_all_safe` | yes | k_event_wait_all_safe calls z_impl_k_event_wait_all_safe at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:956 |
| `call k_% z_impl_k_%` | `k_event_wait_safe` → `z_impl_k_event_wait_safe` | yes | k_event_wait_safe calls z_impl_k_event_wait_safe at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:937 |
| `call k_% z_impl_k_%` | `k_float_disable` → `z_impl_k_float_disable` | yes | k_float_disable calls z_impl_k_float_disable at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1594 |
| `call k_% z_impl_k_%` | `k_float_enable` → `z_impl_k_float_enable` | yes | k_float_enable calls z_impl_k_float_enable at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1611 |
| `call k_% z_impl_k_%` | `k_futex_wait` → `z_impl_k_futex_wait` | yes | k_futex_wait calls z_impl_k_futex_wait at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:777 |
| `call k_% z_impl_k_%` | `k_futex_wake` → `z_impl_k_futex_wake` | yes | k_futex_wake calls z_impl_k_futex_wake at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:794 |
| `call k_% z_impl_k_%` | `k_is_preempt_thread` → `z_impl_k_is_preempt_thread` | yes | k_is_preempt_thread calls z_impl_k_is_preempt_thread at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:404 |
| `call k_% z_impl_k_%` | `k_msgq_alloc_init` → `z_impl_k_msgq_alloc_init` | yes | k_msgq_alloc_init calls z_impl_k_msgq_alloc_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1226 |
| `call k_% z_impl_k_%` | `k_msgq_get` → `z_impl_k_msgq_get` | yes | k_msgq_get calls z_impl_k_msgq_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1279 |
| `call k_% z_impl_k_%` | `k_msgq_get_attrs` → `z_impl_k_msgq_get_attrs` | yes | k_msgq_get_attrs calls z_impl_k_msgq_get_attrs at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1365 |
| `call k_% z_impl_k_%` | `k_msgq_peek` → `z_impl_k_msgq_peek` | yes | k_msgq_peek calls z_impl_k_msgq_peek at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1296 |
| `call k_% z_impl_k_%` | `k_msgq_peek_at` → `z_impl_k_msgq_peek_at` | yes | k_msgq_peek_at calls z_impl_k_msgq_peek_at at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1314 |
| `call k_% z_impl_k_%` | `k_msgq_purge` → `z_impl_k_msgq_purge` | yes | k_msgq_purge calls z_impl_k_msgq_purge at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1331 |
| `call k_% z_impl_k_%` | `k_msgq_put` → `z_impl_k_msgq_put` | yes | k_msgq_put calls z_impl_k_msgq_put at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1244 |
| `call k_% z_impl_k_%` | `k_msgq_put_front` → `z_impl_k_msgq_put_front` | yes | k_msgq_put_front calls z_impl_k_msgq_put_front at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1261 |
| `call k_% z_impl_k_%` | `k_mutex_init` → `z_impl_k_mutex_init` | yes | k_mutex_init calls z_impl_k_mutex_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1024 |
| `call k_% z_impl_k_%` | `k_mutex_lock` → `z_impl_k_mutex_lock` | yes | k_mutex_lock calls z_impl_k_mutex_lock at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1041 |
| `call k_% z_impl_k_%` | `k_mutex_unlock` → `z_impl_k_mutex_unlock` | yes | k_mutex_unlock calls z_impl_k_mutex_unlock at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1057 |
| `call k_% z_impl_k_%` | `k_object_access_grant` → `z_impl_k_object_access_grant` | yes | k_object_access_grant calls z_impl_k_object_access_grant at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:37 |
| `call k_% z_impl_k_%` | `k_object_alloc` → `z_impl_k_object_alloc` | yes | k_object_alloc calls z_impl_k_object_alloc at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:84 |
| `call k_% z_impl_k_%` | `k_object_release` → `z_impl_k_object_release` | yes | k_object_release calls z_impl_k_object_release at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kobject.h:61 |
| `call k_% z_impl_k_%` | `k_pipe_close` → `z_impl_k_pipe_close` | yes | k_pipe_close calls z_impl_k_pipe_close at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1472 |
| `call k_% z_impl_k_%` | `k_pipe_init` → `z_impl_k_pipe_init` | yes | k_pipe_init calls z_impl_k_pipe_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1400 |
| `call k_% z_impl_k_%` | `k_pipe_read` → `z_impl_k_pipe_read` | yes | k_pipe_read calls z_impl_k_pipe_read at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1438 |
| `call k_% z_impl_k_%` | `k_pipe_reset` → `z_impl_k_pipe_reset` | yes | k_pipe_reset calls z_impl_k_pipe_reset at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1455 |
| `call k_% z_impl_k_%` | `k_pipe_write` → `z_impl_k_pipe_write` | yes | k_pipe_write calls z_impl_k_pipe_write at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1419 |
| `call k_% z_impl_k_%` | `k_poll` → `z_impl_k_poll` | yes | k_poll calls z_impl_k_poll at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1490 |
| `call k_% z_impl_k_%` | `k_poll_signal_check` → `z_impl_k_poll_signal_check` | yes | k_poll_signal_check calls z_impl_k_poll_signal_check at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1543 |
| `call k_% z_impl_k_%` | `k_poll_signal_init` → `z_impl_k_poll_signal_init` | yes | k_poll_signal_init calls z_impl_k_poll_signal_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1507 |
| `call k_% z_impl_k_%` | `k_poll_signal_raise` → `z_impl_k_poll_signal_raise` | yes | k_poll_signal_raise calls z_impl_k_poll_signal_raise at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1560 |
| `call k_% z_impl_k_%` | `k_poll_signal_reset` → `z_impl_k_poll_signal_reset` | yes | k_poll_signal_reset calls z_impl_k_poll_signal_reset at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1524 |
| `call k_% z_impl_k_%` | `k_queue_alloc_append` → `z_impl_k_queue_alloc_append` | yes | k_queue_alloc_append calls z_impl_k_queue_alloc_append at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:677 |
| `call k_% z_impl_k_%` | `k_queue_alloc_prepend` → `z_impl_k_queue_alloc_prepend` | yes | k_queue_alloc_prepend calls z_impl_k_queue_alloc_prepend at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:694 |
| `call k_% z_impl_k_%` | `k_queue_cancel_wait` → `z_impl_k_queue_cancel_wait` | yes | k_queue_cancel_wait calls z_impl_k_queue_cancel_wait at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:660 |
| `call k_% z_impl_k_%` | `k_queue_get` → `z_impl_k_queue_get` | yes | k_queue_get calls z_impl_k_queue_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:711 |
| `call k_% z_impl_k_%` | `k_queue_init` → `z_impl_k_queue_init` | yes | k_queue_init calls z_impl_k_queue_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:643 |
| `call k_% z_impl_k_%` | `k_queue_peek_head` → `z_impl_k_queue_peek_head` | yes | k_queue_peek_head calls z_impl_k_queue_peek_head at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:743 |
| `call k_% z_impl_k_%` | `k_queue_peek_tail` → `z_impl_k_queue_peek_tail` | yes | k_queue_peek_tail calls z_impl_k_queue_peek_tail at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:759 |
| `call k_% z_impl_k_%` | `k_reschedule` → `z_impl_k_reschedule` | yes | k_reschedule calls z_impl_k_reschedule at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:355 |
| `call k_% z_impl_k_%` | `k_sched_current_thread_query` → `z_impl_k_sched_current_thread_query` | yes | k_sched_current_thread_query calls z_impl_k_sched_current_thread_query at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:216 |
| `call k_% z_impl_k_%` | `k_sem_give` → `z_impl_k_sem_give` | yes | k_sem_give calls z_impl_k_sem_give at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1175 |
| `call k_% z_impl_k_%` | `k_sem_init` → `z_impl_k_sem_init` | yes | k_sem_init calls z_impl_k_sem_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1141 |
| `call k_% z_impl_k_%` | `k_sem_reset` → `z_impl_k_sem_reset` | yes | k_sem_reset calls z_impl_k_sem_reset at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1192 |
| `call k_% z_impl_k_%` | `k_sem_take` → `z_impl_k_sem_take` | yes | k_sem_take calls z_impl_k_sem_take at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1158 |
| `call k_% z_impl_k_%` | `k_sleep` → `z_impl_k_sleep` | yes | k_sleep calls z_impl_k_sleep at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:135 |
| `call k_% z_impl_k_%` | `k_stack_alloc_init` → `z_impl_k_stack_alloc_init` | yes | k_stack_alloc_init calls z_impl_k_stack_alloc_init at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:973 |
| `call k_% z_impl_k_%` | `k_stack_pop` → `z_impl_k_stack_pop` | yes | k_stack_pop calls z_impl_k_stack_pop at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:1008 |
| `call k_% z_impl_k_%` | `k_stack_push` → `z_impl_k_stack_push` | yes | k_stack_push calls z_impl_k_stack_push at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:990 |
| `call k_% z_impl_k_%` | `k_thread_abort` → `z_impl_k_thread_abort` | yes | k_thread_abort calls z_impl_k_thread_abort at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:233 |
| `call k_% z_impl_k_%` | `k_thread_absolute_deadline_set` → `z_impl_k_thread_absolute_deadline_set` | yes | k_thread_absolute_deadline_set calls z_impl_k_thread_absolute_deadline_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:339 |
| `call k_% z_impl_k_%` | `k_thread_create` → `z_impl_k_thread_create` | yes | k_thread_create calls z_impl_k_thread_create at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:85 |
| `call k_% z_impl_k_%` | `k_thread_custom_data_get` → `z_impl_k_thread_custom_data_get` | yes | k_thread_custom_data_get calls z_impl_k_thread_custom_data_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:436 |
| `call k_% z_impl_k_%` | `k_thread_custom_data_set` → `z_impl_k_thread_custom_data_set` | yes | k_thread_custom_data_set calls z_impl_k_thread_custom_data_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:421 |
| `call k_% z_impl_k_%` | `k_thread_deadline_set` → `z_impl_k_thread_deadline_set` | yes | k_thread_deadline_set calls z_impl_k_thread_deadline_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:321 |
| `call k_% z_impl_k_%` | `k_thread_join` → `z_impl_k_thread_join` | yes | k_thread_join calls z_impl_k_thread_join at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:119 |
| `call k_% z_impl_k_%` | `k_thread_name_copy` → `z_impl_k_thread_name_copy` | yes | k_thread_name_copy calls z_impl_k_thread_name_copy at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:471 |
| `call k_% z_impl_k_%` | `k_thread_name_set` → `z_impl_k_thread_name_set` | yes | k_thread_name_set calls z_impl_k_thread_name_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:453 |
| `call k_% z_impl_k_%` | `k_thread_priority_get` → `z_impl_k_thread_priority_get` | yes | k_thread_priority_get calls z_impl_k_thread_priority_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:285 |
| `call k_% z_impl_k_%` | `k_thread_priority_set` → `z_impl_k_thread_priority_set` | yes | k_thread_priority_set calls z_impl_k_thread_priority_set at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:303 |
| `call k_% z_impl_k_%` | `k_thread_resume` → `z_impl_k_thread_resume` | yes | k_thread_resume calls z_impl_k_thread_resume at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:389 |
| `call k_% z_impl_k_%` | `k_thread_stack_alloc` → `z_impl_k_thread_stack_alloc` | yes | k_thread_stack_alloc calls z_impl_k_thread_stack_alloc at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:36 |
| `call k_% z_impl_k_%` | `k_thread_stack_free` → `z_impl_k_thread_stack_free` | yes | k_thread_stack_free calls z_impl_k_thread_stack_free at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:52 |
| `call k_% z_impl_k_%` | `k_thread_stack_space_get` → `z_impl_k_thread_stack_space_get` | yes | k_thread_stack_space_get calls z_impl_k_thread_stack_space_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:102 |
| `call k_% z_impl_k_%` | `k_thread_suspend` → `z_impl_k_thread_suspend` | yes | k_thread_suspend calls z_impl_k_thread_suspend at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:372 |
| `call k_% z_impl_k_%` | `k_timer_start` → `z_impl_k_timer_start` | yes | k_timer_start calls z_impl_k_timer_start at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:490 |
| `call k_% z_impl_k_%` | `k_timer_status_get` → `z_impl_k_timer_status_get` | yes | k_timer_status_get calls z_impl_k_timer_status_get at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:523 |
| `call k_% z_impl_k_%` | `k_timer_status_sync` → `z_impl_k_timer_status_sync` | yes | k_timer_status_sync calls z_impl_k_timer_status_sync at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:539 |
| `call k_% z_impl_k_%` | `k_timer_stop` → `z_impl_k_timer_stop` | yes | k_timer_stop calls z_impl_k_timer_stop at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:507 |
| `call k_% z_impl_k_%` | `k_uptime_ticks` → `z_impl_k_uptime_ticks` | yes | k_uptime_ticks calls z_impl_k_uptime_ticks at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:626 |
| `call k_% z_impl_k_%` | `k_usleep` → `z_impl_k_usleep` | yes | k_usleep calls z_impl_k_usleep at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:151 |
| `call k_% z_impl_k_%` | `k_wakeup` → `z_impl_k_wakeup` | yes | k_wakeup calls z_impl_k_wakeup at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:201 |
| `call k_% z_impl_k_%` | `k_yield` → `z_impl_k_yield` | yes | k_yield calls z_impl_k_yield at vehicle:build-O0/zephyr/include/generated/zephyr/syscalls/kernel.h:184 |
| `call z_impl_k_msgq_put put_msg_in_queue` | `z_impl_k_msgq_put` → `put_msg_in_queue` | yes | z_impl_k_msgq_put calls put_msg_in_queue at kernel/msg_q.c:227 |
| `call z_impl_k_thread_create thread_schedule_new` | `z_impl_k_thread_create` → `thread_schedule_new` | no | z_impl_k_thread_create calls `thread_schedule_new(new_thread, delay)` at kernel/thread.c:732 |
| `call z_impl_k_sleep z_tick_sleep` | `z_impl_k_sleep` → `z_tick_sleep` | yes | z_impl_k_sleep calls `z_tick_sleep(timeout)` at kernel/sched.c:1146 |
| `call z_impl_k_event_wait k_event_wait_internal` | `z_impl_k_event_wait` → `k_event_wait_internal` | no | z_impl_k_event_wait calls `k_event_wait_internal(event, events, options, timeout)` at kernel/events.c:333, with options computed from reset (:331) |
| `call z_impl_k_event_wait_all k_event_wait_internal` | `z_impl_k_event_wait_all` → `k_event_wait_internal` | no | z_impl_k_event_wait_all calls `k_event_wait_internal(event, events, options, timeout)` at kernel/events.c:354, with options computed from reset |
| `call z_impl_k_event_wait_safe k_event_wait_internal` | `z_impl_k_event_wait_safe` → `k_event_wait_internal` | no | z_impl_k_event_wait_safe calls `k_event_wait_internal(event, events, options, timeout)` at kernel/events.c:373, with options computed from reset |
| `call z_impl_k_event_wait_all_safe k_event_wait_internal` | `z_impl_k_event_wait_all_safe` → `k_event_wait_internal` | no | z_impl_k_event_wait_all_safe calls `k_event_wait_internal(event, events, options, timeout)` at kernel/events.c:393, with options computed from reset |
| `call k_mbox_put mbox_message_put` | `k_mbox_put` → `mbox_message_put` | yes | k_mbox_put calls `mbox_message_put(mbox, tx_msg, timeout)` at kernel/mailbox.c:303 |
| `call k_heap_alloc z_heap_alloc_helper` | `k_heap_alloc` → `z_heap_alloc_helper` | no | k_heap_alloc calls `z_heap_alloc_helper(heap, 0, bytes, timeout, sys_heap_noalign_alloc)` at kernel/kheap.c:123: align is inserted, so bytes and timeout move one parameter on |
| `call k_heap_aligned_alloc z_heap_alloc_helper` | `k_heap_aligned_alloc` → `z_heap_alloc_helper` | yes | k_heap_aligned_alloc calls `z_heap_alloc_helper(heap, align, bytes, timeout, sys_heap_aligned_alloc)` at kernel/kheap.c:140 |
| `call k_work_schedule_for_queue schedule_for_queue_locked` | `k_work_schedule_for_queue` → `schedule_for_queue_locked` | no | k_work_schedule_for_queue calls `schedule_for_queue_locked(&queue, dwork, delay)` at kernel/work.c:1126: the first argument is the address of its queue parameter |
| `call k_work_reschedule_for_queue schedule_for_queue_locked` | `k_work_reschedule_for_queue` → `schedule_for_queue_locked` | no | k_work_reschedule_for_queue calls `schedule_for_queue_locked(&queue, dwork, delay)` at kernel/work.c:1162: the first argument is the address of its queue parameter |
| `call z_impl_k_condvar_wait z_pend_curr` | `z_impl_k_condvar_wait` → `z_pend_curr` | no | z_impl_k_condvar_wait calls `z_pend_curr(&lock, key, &condvar->wait_q, timeout)` at kernel/condvar.c:125 |
| `call z_pend_curr pend_locked` | `z_pend_curr` → `pend_locked` | no | z_pend_curr calls `pend_locked(_current, wait_q, timeout)` at kernel/sched.c:626 |
| `call pend_locked add_thread_timeout` | `pend_locked` → `add_thread_timeout` | no | pend_locked calls `add_thread_timeout(thread, timeout)` at kernel/sched.c:549: the timeout moves from parameter 2 to 1 |
| `inward k_work_schedule k_work_schedule_for_queue` | `k_work_schedule` → `k_work_schedule_for_queue` | no | k_work_schedule calls `k_work_schedule_for_queue(&k_sys_work_q, dwork, delay)` at kernel/work.c:1140: the queue is inserted before dwork |
| `inward k_work_reschedule k_work_reschedule_for_queue` | `k_work_reschedule` → `k_work_reschedule_for_queue` | no | k_work_reschedule calls `k_work_reschedule_for_queue(&k_sys_work_q, dwork, delay)` at kernel/work.c:1175: the queue is inserted before dwork |
| `inward k_work_poll_submit k_work_poll_submit_to_queue` | `k_work_poll_submit` → `k_work_poll_submit_to_queue` | no | k_work_poll_submit calls `k_work_poll_submit_to_queue(&k_sys_work_q, work, events, num_events, timeout)` at kernel/poll.c:781: the queue is inserted before work |

## rtthread

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `rt_thread_startup` (thread) | `thread:p` | src/thread.c:416 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_delete` (thread) | `thread:p` | src/thread.c:610 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_detach` (thread) | `thread:p` | src/thread.c:495 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_close` (thread) | `thread:p` | src/thread.c:447 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_self` (thread) | `(none)` | src/thread.c:386 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_find` (thread) | `name:p` | src/thread.c:1209 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_suspend` (thread) | `thread:p` | src/thread.c:1097 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_suspend_with_flag` (thread) | `thread:p suspend_flag:w` | src/thread.c:1059 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_resume` (thread) | `thread:p` | src/thread.c:1112 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_control` (thread) | `thread:p cmd:w arg:p` | src/thread.c:827 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_get_name` (thread) | `thread:p name:p name_size:w` | src/thread.c:1228 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_idle_sethook` (thread) | `hook:p` | src/idle.c:59 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_idle_delhook` (thread) | `hook:p` | src/idle.c:95 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_get_usage` (thread) | `thread:p` | src/kservice.c:734 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_idle_gethandler` (thread) | `(none)` | src/idle.c:208 | rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_thread_is_idle_thread` (thread) | `thread:p` | src/idle.c:237 | rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_thread_suspend_sethook` (thread) | `hook:p` | src/thread.c:59 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_resume_sethook` (thread) | `hook:p` | src/thread.c:71 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_yield` (scheduler) | `(none)` | src/thread.c:630 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_delay` (scheduler) | `tick:w` | src/thread.c:715 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_mdelay` (scheduler) | `ms:w` | src/thread.c:794 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_delay_until` (scheduler) | `tick:p inc_tick:w` | src/thread.c:731 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_tick_get` (scheduler) | `(none)` | src/clock.c:69 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_tick_from_millisecond` (scheduler) | `ms:w` | src/clock.c:214 | rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_tick_get_millisecond` (scheduler) | `(none)` | src/clock.c:246 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_tick_get_delta` (scheduler) | `base:w` | src/clock.c:83 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_tick_set` (scheduler) | `tick:w` | src/clock.c:97 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_scheduler_sethook` (scheduler) | `hook:p` | src/scheduler_up.c:77 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_scheduler_switch_sethook` (scheduler) | `hook:p` | src/scheduler_up.c:88 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_tick_sethook` (scheduler) | `hook:p` | src/clock.c:51 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_enter_critical` (critical) | `(none)` | src/scheduler_up.c:656 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_exit_critical` (critical) | `(none)` | src/scheduler_up.c:682 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_exit_critical_safe` (critical) | `critical_level:w` | src/scheduler_up.c:633 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_spin_lock` (critical) | `lock:p` | src/cpu_up.c:43 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_spin_unlock` (critical) | `lock:p` | src/cpu_up.c:56 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_spin_lock_irqsave` (critical) | `lock:p` | src/cpu_up.c:73 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_spin_unlock_irqrestore` (critical) | `lock:p level:w` | src/cpu_up.c:92 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_hw_interrupt_disable` (critical) | `(none)` | libcpu/arm/cortex-m3/context_gcc.S:34 (assembly, returns PRIMASK in r0); declared at include/rthw.h:149 | declaration DIE in rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_hw_interrupt_enable` (critical) | `level:w` | libcpu/arm/cortex-m3/context_gcc.S:44 (assembly, writes r0 to PRIMASK); declared at include/rthw.h:150 | declaration DIE in rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_interrupt_enter` (critical) | `(none)` | src/irq.c:100 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_interrupt_leave` (critical) | `(none)` | src/irq.c:117 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_critical_level` (critical) | `(none)` | src/scheduler_up.c:716 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_interrupt_get_nest` (critical) | `(none)` | src/irq.c:136 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_spin_lock_init` (critical) | `lock:p` | src/cpu_up.c:30 | rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_interrupt_enter_sethook` (critical) | `hook:p` | src/irq.c:41 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_interrupt_leave_sethook` (critical) | `hook:p` | src/irq.c:55 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_take` (semaphore) | `sem:p time:w` | src/ipc.c:648 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_take_interruptible` (semaphore) | `sem:p time:w` | src/ipc.c:654 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_take_killable` (semaphore) | `sem:p time:w` | src/ipc.c:660 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_trytake` (semaphore) | `sem:p` | src/ipc.c:680 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_release` (semaphore) | `sem:p` | src/ipc.c:699 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_init` (semaphore) | `sem:p name:p value:w flag:w` | src/ipc.c:379 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_create` (semaphore) | `name:p value:w flag:w` | src/ipc.c:470 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_delete` (semaphore) | `sem:p` | src/ipc.c:509 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_detach` (semaphore) | `sem:p` | src/ipc.c:416 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_sem_control` (semaphore) | `sem:p cmd:w arg:p` | src/ipc.c:762 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_take` (mutex) | `mutex:p time:w` | src/ipc.c:1541 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_take_interruptible` (mutex) | `mutex:p time:w` | src/ipc.c:1547 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_take_killable` (mutex) | `mutex:p time:w` | src/ipc.c:1553 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_trytake` (mutex) | `mutex:p` | src/ipc.c:1574 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_release` (mutex) | `mutex:p` | src/ipc.c:1593 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_init` (mutex) | `mutex:p name:p flag:w` | src/ipc.c:1010 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_create` (mutex) | `name:p flag:w` | src/ipc.c:1236 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_delete` (mutex) | `mutex:p` | src/ipc.c:1286 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_detach` (mutex) | `mutex:p` | src/ipc.c:1057 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_control` (mutex) | `mutex:p cmd:w arg:p` | src/ipc.c:1757 | rtthread-vehicle-O0, rtthread-vehicle-O2 |
| `rt_mutex_setprioceiling` (mutex) | `mutex:p priority:w` | src/ipc.c:1154 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_getprioceiling` (mutex) | `mutex:p` | src/ipc.c:1197 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_get_owner` (mutex) | `mutex:p` | include/rtthread.h:479 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mutex_get_hold` (mutex) | `mutex:p` | include/rtthread.h:483 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_condvar_init` (condvar) | `cv:p name:p` | components/drivers/ipc/condvar.c:25 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_condvar_timedwait` (condvar) | `cv:p mtx:p suspend_flag:w timeout:w` | components/drivers/ipc/condvar.c:73 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_condvar_signal` (condvar) | `cv:p` | components/drivers/ipc/condvar.c:151 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_condvar_broadcast` (condvar) | `cv:p` | components/drivers/ipc/condvar.c:163 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_recv` (event) | `event:p set:w option:w timeout:w recved:p` | src/ipc.c:2251 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_recv_interruptible` (event) | `event:p set:w option:w timeout:w recved:p` | src/ipc.c:2261 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_recv_killable` (event) | `event:p set:w option:w timeout:w recved:p` | src/ipc.c:2271 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_send` (event) | `event:p set:w` | src/ipc.c:1988 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_init` (event) | `event:p name:p flag:w` | src/ipc.c:1810 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_create` (event) | `name:p flag:w` | src/ipc.c:1902 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_delete` (event) | `event:p` | src/ipc.c:1948 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_detach` (event) | `event:p` | src/ipc.c:1852 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_event_control` (event) | `event:p cmd:w arg:p` | src/ipc.c:2294 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_signal_wait` (signal) | `set:p si:p timeout:w` | src/signal.c:333 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_signal_install` (signal) | `signo:w handler:p` | src/signal.c:233 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_signal_mask` (signal) | `signo:w` | src/signal.c:275 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_signal_unmask` (signal) | `signo:w` | src/signal.c:298 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_kill` (signal) | `tid:p sig:w` | src/signal.c:593 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_init` (completion) | `completion:p` | components/drivers/ipc/completion_up.c:40 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wait` (completion) | `completion:p timeout:w` | components/drivers/ipc/completion_comm.c:76 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wait_noisr` (completion) | `completion:p timeout:w` | components/drivers/ipc/completion_comm.c:54 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wait_flags` (completion) | `completion:p timeout:w suspend_flag:w` | components/drivers/ipc/completion_up.c:65 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wait_flags_noisr` (completion) | `completion:p timeout:w suspend_flag:w` | components/drivers/ipc/completion_up.c:168 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_done` (completion) | `completion:p` | components/drivers/ipc/completion_comm.c:19 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wakeup` (completion) | `completion:p` | components/drivers/ipc/completion_comm.c:33 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_completion_wakeup_by_errno` (completion) | `completion:p thread_errno:w` | components/drivers/ipc/completion_up.c:184 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_recv` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3953 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_recv` (queue) | `mb:p value:p timeout:w` | src/ipc.c:3005 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_recv_interruptible` (queue) | `mb:p value:p timeout:w` | src/ipc.c:3011 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_recv_killable` (queue) | `mb:p value:p timeout:w` | src/ipc.c:3017 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send` (queue) | `mb:p value:w` | src/ipc.c:2764 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send_interruptible` (queue) | `mb:p value:w` | src/ipc.c:2770 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send_killable` (queue) | `mb:p value:w` | src/ipc.c:2776 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send_wait` (queue) | `mb:p value:w timeout:w` | src/ipc.c:2724 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send_wait_interruptible` (queue) | `mb:p value:w timeout:w` | src/ipc.c:2732 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_send_wait_killable` (queue) | `mb:p value:w timeout:w` | src/ipc.c:2740 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_urgent` (queue) | `mb:p value:w` | src/ipc.c:2798 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_init` (queue) | `mb:p name:p msgpool:p size:w flag:w` | src/ipc.c:2372 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_create` (queue) | `name:p size:w flag:w` | src/ipc.c:2479 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_delete` (queue) | `mb:p` | src/ipc.c:2539 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_detach` (queue) | `mb:p` | src/ipc.c:2424 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mb_control` (queue) | `mb:p cmd:w arg:p` | src/ipc.c:3037 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_recv_interruptible` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3962 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_recv_killable` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3971 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_recv_prio` (queue) | `mq:p buffer:p size:w prio:p timeout:w suspend_flag:w` | src/ipc.c:3988 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send` (queue) | `mq:p buffer:p size:w` | src/ipc.c:3648 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_interruptible` (queue) | `mq:p buffer:p size:w` | src/ipc.c:3654 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_killable` (queue) | `mq:p buffer:p size:w` | src/ipc.c:3660 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_wait` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3600 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_wait_interruptible` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3609 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_wait_killable` (queue) | `mq:p buffer:p size:w timeout:w` | src/ipc.c:3618 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_send_wait_prio` (queue) | `mq:p buffer:p size:w prio:w timeout:w suspend_flag:w` | src/ipc.c:3979 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_urgent` (queue) | `mq:p buffer:p size:w` | src/ipc.c:3683 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_init` (queue) | `mq:p name:p msgpool:p msg_size:w pool_size:w flag:w` | src/ipc.c:3123 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_create` (queue) | `name:p msg_size:w max_msgs:w flag:w` | src/ipc.c:3260 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_delete` (queue) | `mq:p` | src/ipc.c:3346 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_detach` (queue) | `mq:p` | src/ipc.c:3204 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mq_control` (queue) | `mq:p cmd:w arg:p` | src/ipc.c:4013 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_init` (queue) | `queue:p size:w lwm:w evt_notify:p` | components/drivers/ipc/dataqueue.c:57 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_push` (queue) | `queue:p data_ptr:p data_size:w timeout:w` | components/drivers/ipc/dataqueue.c:106 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_pop` (queue) | `queue:p data_ptr:p size:p timeout:w` | components/drivers/ipc/dataqueue.c:224 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_peek` (queue) | `queue:p data_ptr:p size:p` | components/drivers/ipc/dataqueue.c:346 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_pipe_create` (queue) | `name:p bufsz:w` | components/drivers/ipc/pipe.c:622 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_pipe_read` (queue) | `device:p pos:w buffer:p count:w` | components/drivers/ipc/pipe.c:500 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_pipe_write` (queue) | `device:p pos:w buffer:p count:w` | components/drivers/ipc/pipe.c:548 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_len` (queue) | `queue:p` | components/drivers/ipc/dataqueue.c:446 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_reset` (queue) | `queue:p` | components/drivers/ipc/dataqueue.c:379 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_data_queue_deinit` (queue) | `queue:p` | components/drivers/ipc/dataqueue.c:419 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_pipe_delete` (queue) | `name:p` | components/drivers/ipc/pipe.c:689 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_start` (timer) | `timer:p` | src/timer.c:562 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_stop` (timer) | `timer:p` | src/timer.c:626 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_control` (timer) | `timer:p cmd:w arg:p` | src/timer.c:665 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_init` (timer) | `timer:p name:p timeout:p parameter:p time:w flag:w` | src/timer.c:267 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_create` (timer) | `name:p timeout:p parameter:p time:w flag:w` | src/timer.c:345 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_delete` (timer) | `timer:p` | src/timer.c:377 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_detach` (timer) | `timer:p` | src/timer.c:293 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_work_init` (timer) | `work:p work_func:p work_data:p` | components/drivers/ipc/workqueue.c:191 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_create` (timer) | `name:p stack_size:w priority:w` | components/drivers/ipc/workqueue.c:217 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_destroy` (timer) | `queue:p` | components/drivers/ipc/workqueue.c:254 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_dowork` (timer) | `queue:p work:p` | components/drivers/ipc/workqueue.c:275 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_submit_work` (timer) | `queue:p work:p ticks:w` | components/drivers/ipc/workqueue.c:297 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_urgent_work` (timer) | `queue:p work:p` | components/drivers/ipc/workqueue.c:315 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_cancel_work` (timer) | `queue:p work:p` | components/drivers/ipc/workqueue.c:343 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_cancel_work_sync` (timer) | `queue:p work:p` | components/drivers/ipc/workqueue.c:360 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_workqueue_cancel_all_work` (timer) | `queue:p` | components/drivers/ipc/workqueue.c:386 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_work_submit` (timer) | `work:p ticks:w` | components/drivers/ipc/workqueue.c:426 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_work_urgent` (timer) | `work:p` | components/drivers/ipc/workqueue.c:438 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_work_cancel` (timer) | `work:p` | components/drivers/ipc/workqueue.c:451 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_next_timeout_tick` (timer) | `(none)` | src/timer.c:780 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_enter_sethook` (timer) | `hook:p` | src/timer.c:77 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_timer_exit_sethook` (timer) | `hook:p` | src/timer.c:88 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_wait` (waitqueue) | `queue:p condition:w msec:w` | components/drivers/ipc/waitqueue.c:267 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_wait_killable` (waitqueue) | `queue:p condition:w msec:w` | components/drivers/ipc/waitqueue.c:272 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_wait_interruptible` (waitqueue) | `queue:p condition:w msec:w` | components/drivers/ipc/waitqueue.c:277 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_wakeup` (waitqueue) | `queue:p key:p` | components/drivers/ipc/waitqueue.c:80 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_wakeup_all` (waitqueue) | `queue:p key:p` | components/drivers/ipc/waitqueue.c:136 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_add` (waitqueue) | `queue:p node:p` | components/drivers/ipc/waitqueue.c:29 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_wqueue_remove` (waitqueue) | `node:p` | components/drivers/ipc/waitqueue.c:44 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_alloc` (memory) | `mp:p time:w` | src/mempool.c:281 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_free` (memory) | `block:p` | src/mempool.c:373 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_init` (memory) | `mp:p name:p start:p size:w block_size:w` | src/mempool.c:84 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_create` (memory) | `name:p block_count:w block_size:w` | src/mempool.c:176 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_delete` (memory) | `mp:p` | src/mempool.c:243 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_detach` (memory) | `mp:p` | src/mempool.c:142 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_malloc` (memory) | `size:w` | src/kservice.c:1152 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_free` (memory) | `ptr:p` | src/kservice.c:1231 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_calloc` (memory) | `count:w size:w` | src/kservice.c:1210 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_realloc` (memory) | `ptr:p newsize:w` | src/kservice.c:1178 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_malloc_align` (memory) | `size:w align:w` | src/kservice.c:1310 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_free_align` (memory) | `ptr:p` | src/kservice.c:1356 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_alloc` (memory) | `heap:p size:w` | src/memheap.c:187 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_free` (memory) | `ptr:p` | src/memheap.c:594 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_realloc` (memory) | `heap:p ptr:p newsize:w` | src/memheap.c:362 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_smem_alloc` (memory) | `m:p size:w` | src/mem.c:276 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_smem_free` (memory) | `rmem:p` | src/mem.c:502 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_alloc` (memory) | `m:p size:w` | src/slab.c:490 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_free` (memory) | `m:p ptr:p` | src/slab.c:738 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memory_info` (memory) | `total:p used:p max_used:p` | src/kservice.c:1257 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_smem_init` (memory) | `name:p begin_addr:p size:w` | src/mem.c:175 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_smem_realloc` (memory) | `m:p rmem:p newsize:w` | src/mem.c:408 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_smem_detach` (memory) | `m:p` | src/mem.c:249 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_init` (memory) | `memheap:p name:p start_addr:p size:w` | src/memheap.c:79 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_info` (memory) | `heap:p total:p used:p max_used:p` | src/memheap.c:736 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_memheap_detach` (memory) | `heap:p` | src/memheap.c:164 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_init` (memory) | `name:p begin_addr:p size:w` | src/slab.c:324 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_realloc` (memory) | `m:p ptr:p size:w` | src/slab.c:669 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_page_alloc` (memory) | `m:p npages:w` | src/slab.c:216 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_page_free` (memory) | `m:p addr:p npages:w` | src/slab.c:257 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_slab_detach` (memory) | `m:p` | src/slab.c:393 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_malloc_sethook` (memory) | `hook:p` | src/kservice.c:947 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_free_sethook` (memory) | `hook:p` | src/kservice.c:980 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_alloc_sethook` (memory) | `hook:p` | src/mempool.c:43 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_mp_free_sethook` (memory) | `hook:p` | src/mempool.c:54 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_allocate` (object) | `type:w name:p` | src/object.c:476 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_delete` (object) | `object:p` | src/object.c:555 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_find` (object) | `name:p type:w` | src/object.c:713 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_get_type` (object) | `object:p` | src/object.c:614 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_is_systemobject` (object) | `object:p` | src/object.c:595 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_get_name` (object) | `object:p name:p name_size:w` | src/object.c:743 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_get_length` (object) | `type:w` | src/object.c:271 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_get_pointers` (object) | `type:w pointers:p maxlen:w` | src/object.c:305 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_get_information` (object) | `type:w` | src/object.c:250 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_custom_object_create` (object) | `name:p data:p data_destroy:p` | src/object.c:773 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_attach_sethook` (object) | `hook:p` | src/object.c:169 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_detach_sethook` (object) | `hook:p` | src/object.c:180 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_trytake_sethook` (object) | `hook:p` | src/object.c:198 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_take_sethook` (object) | `hook:p` | src/object.c:217 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_object_put_sethook` (object) | `hook:p` | src/object.c:228 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_init` (ENTRY only) | `thread:p name:p entry:p parameter:p stack_start:p stack_size:w priority:w tick:w` | src/thread.c:349 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `rt_thread_create` (ENTRY only) | `name:p entry:p parameter:p stack_size:w priority:w tick:w` | src/thread.c:560 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `pthread_create` (ENTRY only) | `pid:p attr:p start:p parameter:p` | components/libc/posix/pthreads/pthread.c:388 | source only |
| `_rt_sem_take` (layer helper) | `sem:p timeout:w suspend_flag:w` | src/ipc.c:561 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_mutex_take` (layer helper) | `mutex:p timeout:w suspend_flag:w` | src/ipc.c:1329 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_event_recv` (layer helper) | `event:p set:w option:w timeout:w recved:p suspend_flag:w` | src/ipc.c:2124 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_mb_send_wait` (layer helper) | `mb:p value:w timeout:w suspend_flag:w` | src/ipc.c:2592 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_mb_recv` (layer helper) | `mb:p value:p timeout:w suspend_flag:w` | src/ipc.c:2875 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_mq_send_wait` (layer helper) | `mq:p buffer:p size:w prio:w timeout:w suspend_flag:w` | src/ipc.c:3407 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_mq_recv` (layer helper) | `mq:p buffer:p size:w prio:p timeout:w suspend_flag:w` | src/ipc.c:3790 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_rt_wqueue_wait` (layer helper) | `queue:p condition:w msec:w suspend_flag:w` | components/drivers/ipc/waitqueue.c:199 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_workqueue_submit_work` (layer helper) | `queue:p work:p ticks:w` | components/drivers/ipc/workqueue.c:115 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_thread_sleep` (layer helper) | `tick:w` | src/thread.c:652 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |
| `_waitq_inqueue` (layer helper) | `queue:p node:p timeout:w suspend_flag:w` | components/drivers/ipc/condvar.c:37 | rtthread-vehicle-O0, rtthread-vehicle-O2, rtthread-vehicle-lto |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `call rt_sem_take _rt_sem_take` | `rt_sem_take` → `_rt_sem_take` | yes | rt_sem_take calls _rt_sem_take at src/ipc.c:650 |
| `call rt_sem_take_interruptible _rt_sem_take` | `rt_sem_take_interruptible` → `_rt_sem_take` | yes | rt_sem_take_interruptible calls _rt_sem_take at src/ipc.c:656 |
| `call rt_sem_take_killable _rt_sem_take` | `rt_sem_take_killable` → `_rt_sem_take` | yes | rt_sem_take_killable calls _rt_sem_take at src/ipc.c:662 |
| `call rt_mutex_take _rt_mutex_take` | `rt_mutex_take` → `_rt_mutex_take` | yes | rt_mutex_take calls _rt_mutex_take at src/ipc.c:1543 |
| `call rt_mutex_take_interruptible _rt_mutex_take` | `rt_mutex_take_interruptible` → `_rt_mutex_take` | yes | rt_mutex_take_interruptible calls _rt_mutex_take at src/ipc.c:1549 |
| `call rt_mutex_take_killable _rt_mutex_take` | `rt_mutex_take_killable` → `_rt_mutex_take` | yes | rt_mutex_take_killable calls _rt_mutex_take at src/ipc.c:1555 |
| `call rt_event_recv _rt_event_recv` | `rt_event_recv` → `_rt_event_recv` | yes | rt_event_recv calls _rt_event_recv at src/ipc.c:2257 |
| `call rt_event_recv_interruptible _rt_event_recv` | `rt_event_recv_interruptible` → `_rt_event_recv` | yes | rt_event_recv_interruptible calls _rt_event_recv at src/ipc.c:2267 |
| `call rt_event_recv_killable _rt_event_recv` | `rt_event_recv_killable` → `_rt_event_recv` | yes | rt_event_recv_killable calls _rt_event_recv at src/ipc.c:2277 |
| `call rt_mb_send_wait _rt_mb_send_wait` | `rt_mb_send_wait` → `_rt_mb_send_wait` | yes | rt_mb_send_wait calls _rt_mb_send_wait at src/ipc.c:2728 |
| `call rt_mb_send_wait_interruptible _rt_mb_send_wait` | `rt_mb_send_wait_interruptible` → `_rt_mb_send_wait` | yes | rt_mb_send_wait_interruptible calls _rt_mb_send_wait at src/ipc.c:2736 |
| `call rt_mb_send_wait_killable _rt_mb_send_wait` | `rt_mb_send_wait_killable` → `_rt_mb_send_wait` | yes | rt_mb_send_wait_killable calls _rt_mb_send_wait at src/ipc.c:2744 |
| `call rt_mb_recv _rt_mb_recv` | `rt_mb_recv` → `_rt_mb_recv` | yes | rt_mb_recv calls _rt_mb_recv at src/ipc.c:3007 |
| `call rt_mb_recv_interruptible _rt_mb_recv` | `rt_mb_recv_interruptible` → `_rt_mb_recv` | yes | rt_mb_recv_interruptible calls _rt_mb_recv at src/ipc.c:3013 |
| `call rt_mb_recv_killable _rt_mb_recv` | `rt_mb_recv_killable` → `_rt_mb_recv` | yes | rt_mb_recv_killable calls _rt_mb_recv at src/ipc.c:3019 |
| `call rt_mq_send_wait_prio _rt_mq_send_wait` | `rt_mq_send_wait_prio` → `_rt_mq_send_wait` | yes | rt_mq_send_wait_prio calls _rt_mq_send_wait at src/ipc.c:3986 |
| `call rt_mq_recv_prio _rt_mq_recv` | `rt_mq_recv_prio` → `_rt_mq_recv` | yes | rt_mq_recv_prio calls _rt_mq_recv at src/ipc.c:3995 |
| `call rt_wqueue_wait _rt_wqueue_wait` | `rt_wqueue_wait` → `_rt_wqueue_wait` | yes | rt_wqueue_wait calls _rt_wqueue_wait at components/drivers/ipc/waitqueue.c:269 |
| `call rt_wqueue_wait_killable _rt_wqueue_wait` | `rt_wqueue_wait_killable` → `_rt_wqueue_wait` | yes | rt_wqueue_wait_killable calls _rt_wqueue_wait at components/drivers/ipc/waitqueue.c:274 |
| `call rt_wqueue_wait_interruptible _rt_wqueue_wait` | `rt_wqueue_wait_interruptible` → `_rt_wqueue_wait` | yes | rt_wqueue_wait_interruptible calls _rt_wqueue_wait at components/drivers/ipc/waitqueue.c:279 |
| `inward rt_mb_send rt_mb_send_wait` | `rt_mb_send` → `rt_mb_send_wait` | yes | rt_mb_send calls `rt_mb_send_wait(mb, value, 0)` at src/ipc.c:2766: it takes no timeout and passes 0 itself, so it is followed only inward |
| `inward rt_mb_send_interruptible rt_mb_send_wait_interruptible` | `rt_mb_send_interruptible` → `rt_mb_send_wait_interruptible` | yes | rt_mb_send_interruptible calls `rt_mb_send_wait_interruptible(mb, value, 0)` at src/ipc.c:2772: it takes no timeout and passes 0 itself, so it is followed only inward |
| `inward rt_mb_send_killable rt_mb_send_wait_killable` | `rt_mb_send_killable` → `rt_mb_send_wait_killable` | yes | rt_mb_send_killable calls `rt_mb_send_wait_killable(mb, value, 0)` at src/ipc.c:2778: it takes no timeout and passes 0 itself, so it is followed only inward |
| `inward rt_mq_send rt_mq_send_wait` | `rt_mq_send` → `rt_mq_send_wait` | yes | rt_mq_send calls `rt_mq_send_wait(mq, buffer, size, 0)` at src/ipc.c:3650: it takes no timeout and passes 0 itself, so it is followed only inward |
| `inward rt_mq_send_interruptible rt_mq_send_wait_interruptible` | `rt_mq_send_interruptible` → `rt_mq_send_wait_interruptible` | yes | rt_mq_send_interruptible calls `rt_mq_send_wait_interruptible(mq, buffer, size, 0)` at src/ipc.c:3656: it takes no timeout and passes 0 itself, so it is followed only inward |
| `inward rt_mq_send_killable rt_mq_send_wait_killable` | `rt_mq_send_killable` → `rt_mq_send_wait_killable` | yes | rt_mq_send_killable calls `rt_mq_send_wait_killable(mq, buffer, size, 0)` at src/ipc.c:3662: it takes no timeout and passes 0 itself, so it is followed only inward |
| `call rt_mq_send_wait _rt_mq_send_wait` | `rt_mq_send_wait` → `_rt_mq_send_wait` | no | rt_mq_send_wait calls `_rt_mq_send_wait(mq, buffer, size, 0, timeout, RT_UNINTERRUPTIBLE)` at src/ipc.c:3605 |
| `call rt_mq_send_wait_interruptible _rt_mq_send_wait` | `rt_mq_send_wait_interruptible` → `_rt_mq_send_wait` | no | rt_mq_send_wait_interruptible calls `_rt_mq_send_wait(mq, buffer, size, 0, timeout, RT_INTERRUPTIBLE)` at src/ipc.c:3614 |
| `call rt_mq_send_wait_killable _rt_mq_send_wait` | `rt_mq_send_wait_killable` → `_rt_mq_send_wait` | no | rt_mq_send_wait_killable calls `_rt_mq_send_wait(mq, buffer, size, 0, timeout, RT_KILLABLE)` at src/ipc.c:3623 |
| `call rt_mq_recv _rt_mq_recv` | `rt_mq_recv` → `_rt_mq_recv` | no | rt_mq_recv calls `_rt_mq_recv(mq, buffer, size, 0, timeout, RT_UNINTERRUPTIBLE)` at src/ipc.c:3958 |
| `call rt_mq_recv_interruptible _rt_mq_recv` | `rt_mq_recv_interruptible` → `_rt_mq_recv` | no | rt_mq_recv_interruptible calls `_rt_mq_recv(mq, buffer, size, 0, timeout, RT_INTERRUPTIBLE)` at src/ipc.c:3967 |
| `call rt_mq_recv_killable _rt_mq_recv` | `rt_mq_recv_killable` → `_rt_mq_recv` | no | rt_mq_recv_killable calls `_rt_mq_recv(mq, buffer, size, 0, timeout, RT_KILLABLE)` at src/ipc.c:3976 |
| `call rt_completion_wait rt_completion_wait_flags` | `rt_completion_wait` → `rt_completion_wait_flags` | yes | rt_completion_wait calls `rt_completion_wait_flags(completion, timeout, RT_UNINTERRUPTIBLE)` at components/drivers/ipc/completion_comm.c:79 |
| `call rt_completion_wait_flags_noisr rt_completion_wait_flags` | `rt_completion_wait_flags_noisr` → `rt_completion_wait_flags` | yes | rt_completion_wait_flags_noisr calls `rt_completion_wait_flags(completion, timeout, suspend_flag)` at components/drivers/ipc/completion_up.c:171 (RT_USING_SMP off; with SMP, completion_mp.c:183 calls the other way round) |
| `call rt_completion_wait_noisr rt_completion_wait_flags_noisr` | `rt_completion_wait_noisr` → `rt_completion_wait_flags_noisr` | yes | rt_completion_wait_noisr calls `rt_completion_wait_flags_noisr(completion, timeout, RT_UNINTERRUPTIBLE)` at components/drivers/ipc/completion_comm.c:57 |
| `call rt_workqueue_submit_work _workqueue_submit_work` | `rt_workqueue_submit_work` → `_workqueue_submit_work` | yes | rt_workqueue_submit_work calls `_workqueue_submit_work(queue, work, ticks)` at components/drivers/ipc/workqueue.c:303 |
| `call rt_thread_delay _thread_sleep` | `rt_thread_delay` → `_thread_sleep` | yes | rt_thread_delay calls `_thread_sleep(tick)` at src/thread.c:717 |
| `call rt_thread_mdelay _thread_sleep` | `rt_thread_mdelay` → `_thread_sleep` | no | rt_thread_mdelay calls `_thread_sleep(tick)` at src/thread.c:800 with tick = rt_tick_from_millisecond(ms) (:798) |
| `call rt_condvar_timedwait _waitq_inqueue` | `rt_condvar_timedwait` → `_waitq_inqueue` | no | rt_condvar_timedwait calls `_waitq_inqueue(&cv->event, &node, timeout, RT_INTERRUPTIBLE)` at components/drivers/ipc/condvar.c:105 (RT_KILLABLE at :107) |

## nuttx

| TYPE | bytes | condition | evidence |
| --- | --- | --- | --- |
| `sclock_t` | 4 | CONFIG_SYSTEM_TIME64=n (Kconfig default); 8 bytes when y | include/nuttx/clock.h:309-313 (int64_t or int32_t); sched/Kconfig:180-182 (default n); vehicle build-qemu-O0/.config:354 |
| `clock_t` | 4 | CONFIG_SYSTEM_TIME64=n (Kconfig default); 8 bytes when y | include/sys/types.h:252-257 (uint64_t or uint32_t); sched/Kconfig:180-182 (default n); vehicle build-qemu-O0/.config:354 |

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `sched_yield` (scheduler) | `(none)` | sched/sched/sched_yield.c:54 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_yield` (scheduler) | `(none)` | libs/libc/pthread/pthread_yield.c:51 | source only |
| `sched_lock` (scheduler) | `(none)` | sched/sched/sched_lock.c:134 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_unlock` (scheduler) | `(none)` | sched/sched/sched_unlock.c:190 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_lockcount` (scheduler) | `(none)` | sched/sched/sched_lockcount.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_setparam` (scheduler) | `pid:w param:p` | sched/sched/sched_setparam.c:249 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_getparam` (scheduler) | `pid:w param:p` | sched/sched/sched_getparam.c:173 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_setscheduler` (scheduler) | `pid:w policy:w param:p` | sched/sched/sched_setscheduler.c:316 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_getscheduler` (scheduler) | `pid:w` | sched/sched/sched_getscheduler.c:124 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_get_priority_max` (scheduler) | `policy:w` | libs/libc/sched/sched_getprioritymax.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_get_priority_min` (scheduler) | `policy:w` | libs/libc/sched/sched_getprioritymin.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_rr_get_interval` (scheduler) | `pid:w interval:p` | sched/sched/sched_rrgetinterval.c:70 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setschedparam` (scheduler) | `thread:w policy:w param:p` | sched/pthread/pthread_setschedparam.c:91 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setschedprio` (scheduler) | `thread:w prio:w` | sched/pthread/pthread_setschedprio.c:67 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_getschedparam` (scheduler) | `thread:w policy:p param:p` | sched/pthread/pthread_getschedparam.c:78 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsched_set_param` (scheduler) | `pid:w param:p` | sched/sched/sched_setparam.c:79 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsched_set_scheduler` (scheduler) | `pid:w policy:w param:p` | sched/sched/sched_setscheduler.c:80 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsched_set_priority` (scheduler) | `tcb:p sched_priority:w` | sched/sched/sched_setpriority.c:379 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `usleep` (scheduler) | `usec:w` | libs/libc/unistd/lib_usleep.c:97 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sleep` (scheduler) | `seconds:w` | libs/libc/unistd/lib_sleep.c:96 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nanosleep` (scheduler) | `rqtp:p rmtp:p` | libs/libc/time/lib_nanosleep.c:84 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock_nanosleep` (scheduler) | `clockid:w flags:w rqtp:p rmtp:p` | sched/signal/sig_nanosleep.c:178 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_usleep` (scheduler) | `usec:w` | sched/signal/sig_usleep.c:70 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_sleep` (scheduler) | `seconds:w` | sched/signal/sig_sleep.c:71 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_nanosleep` (scheduler) | `rqtp:p rmtp:p` | sched/signal/sig_nanosleep.c:93 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock_systime_ticks` (scheduler) | `(none)` | sched/clock/clock_systime_ticks.c:78 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock_systime_timespec` (scheduler) | `ts:p` | sched/clock/clock_systime_timespec.c:62 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock_gettime` (scheduler) | `clock_id:w tp:p` | sched/clock/clock_gettime.c:174 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxclock_gettime` (scheduler) | `clock_id:w tp:p` | sched/clock/clock_gettime.c:89 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gettimeofday` (scheduler) | `tv:p tz:p` | libs/libc/time/lib_gettimeofday.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `time` (scheduler) | `tloc:p` | libs/libc/time/lib_time.c:63 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock` (scheduler) | `(none)` | sched/clock/clock.c:63 | source only |
| `up_mdelay` (scheduler) | `milliseconds:w` | drivers/timers/arch_timer.c:440 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `up_udelay` (scheduler) | `microseconds:w` | drivers/timers/arch_timer.c:455 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sched_getcpu` (scheduler) | `(none)` | sched/sched/sched_getcpu.c:64 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `clock_settime` (scheduler) | `clock_id:w tp:p` | sched/clock/clock_settime.c:115 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxtask_activate` (thread) | `tcb:p` | sched/task/task_activate.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `posix_spawn` (thread) | `pid:p path:p file_actions:p attr:p argv:p envp:p` | sched/task/task_posixspawn.c:218 | source only |
| `pthread_join` (thread) | `thread:w pexit_value:p` | sched/pthread/pthread_join.c:74 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_detach` (thread) | `thread:w` | sched/pthread/pthread_detach.c:65 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nx_pthread_exit` (thread) | `exit_value:p` | sched/pthread/pthread_exit.c:65 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_self` (thread) | `(none)` | libs/libc/pthread/pthread_self.c:47 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_key_create` (thread) | `key:p destructor:p` | libs/libc/pthread/pthread_keycreate.c:87 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_key_delete` (thread) | `key:w` | libs/libc/pthread/pthread_keydelete.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setspecific` (thread) | `key:w value:p` | libs/libc/pthread/pthread_setspecific.c:76 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_getspecific` (thread) | `key:w` | libs/libc/pthread/pthread_getspecific.c:65 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_delete` (thread) | `pid:w` | sched/task/task_delete.c:169 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxtask_delete` (thread) | `pid:w` | sched/task/task_delete.c:67 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_restart` (thread) | `pid:w` | sched/task/task_restart.c:309 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `_exit` (thread) | `status:w` | sched/task/exit.c:56 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `waitpid` (thread) | `pid:w stat_loc:p options:w` | sched/sched/sched_waitpid.c:608 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsched_waitpid` (thread) | `pid:w stat_loc:p options:w` | sched/sched/sched_waitpid.c:215 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wait` (thread) | `stat_loc:p` | sched/sched/sched_wait.c:69 | source only |
| `waitid` (thread) | `idtype:w id:w info:p options:w` | sched/sched/sched_waitid.c:149 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `fork` (thread) | `(none)` | libs/libc/unistd/lib_fork.c:153 | source only |
| `vfork` (thread) | `(none)` | libs/libc/unistd/lib_fork.c:198 | source only |
| `gettid` (thread) | `(none)` | sched/task/task_gettid.c:109 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `getpid` (thread) | `(none)` | sched/task/task_getpid.c:101 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `getppid` (thread) | `(none)` | sched/task/task_getppid.c:128 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setcancelstate` (thread) | `state:w oldstate:p` | libs/libc/pthread/pthread_setcancelstate.c:69 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setcanceltype` (thread) | `type:w oldtype:p` | libs/libc/pthread/pthread_setcanceltype.c:67 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cleanup_push` (thread) | `routine:p arg:p` | libs/libc/pthread/pthread_cleanup.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `atexit` (thread) | `func:p` | libs/libc/stdlib/lib_atexit.c:187 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_setname_np` (thread) | `thread:w name:p` | libs/libc/pthread/pthread_setname_np.c:53 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_getname_np` (thread) | `thread:w name:p len:w` | libs/libc/pthread/pthread_getname_np.c:54 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_tls_alloc` (thread) | `dtor:p` | libs/libc/tls/task_tls_destruct.c:76 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_tls_set_value` (thread) | `tlsindex:w tlsvalue:w` | libs/libc/tls/task_tls.c:86 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_tls_get_value` (thread) | `tlsindex:w` | libs/libc/tls/task_tls.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `setenv` (thread) | `name:p value:p overwrite:w` | sched/environ/env_setenv.c:70 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `getenv` (thread) | `name:p` | sched/environ/env_getenv.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `unsetenv` (thread) | `name:p` | sched/environ/env_unsetenv.c:62 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_init` (semaphore) | `sem:p pshared:w value:w` | libs/libc/semaphore/sem_init.c:117 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_wait` (semaphore) | `sem:p` | libs/libc/semaphore/sem_wait.c:59 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_trywait` (semaphore) | `sem:p` | libs/libc/semaphore/sem_trywait.c:58 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_post` (semaphore) | `sem:p` | libs/libc/semaphore/sem_post.c:66 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_destroy` (semaphore) | `sem:p` | libs/libc/semaphore/sem_destroy.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_timedwait` (semaphore) | `sem:p abstime:p` | libs/libc/semaphore/sem_timedwait.c:71 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_clockwait` (semaphore) | `sem:p clockid:w abstime:p` | libs/libc/semaphore/sem_clockwait.c:76 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_getvalue` (semaphore) | `sem:p sval:p` | libs/libc/semaphore/sem_getvalue.c:98 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_setprotocol` (semaphore) | `sem:p protocol:w` | libs/libc/semaphore/sem_setprotocol.c:145 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_getprotocol` (semaphore) | `sem:p protocol:p` | libs/libc/semaphore/sem_getprotocol.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_close` (semaphore) | `sem:p` | libs/libc/semaphore/sem_close.c:63 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sem_unlink` (semaphore) | `name:p` | libs/libc/semaphore/sem_unlink.c:58 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_init` (semaphore) | `sem:p pshared:w value:w` | libs/libc/semaphore/sem_init.c:65 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_wait` (semaphore) | `sem:p` | sched/semaphore/sem_wait.c:248 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_wait_uninterruptible` (semaphore) | `sem:p` | sched/semaphore/sem_wait.c:290 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_trywait` (semaphore) | `sem:p` | sched/semaphore/sem_trywait.c:138 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_post` (semaphore) | `sem:p` | sched/semaphore/sem_post.c:254 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_tickwait` (semaphore) | `sem:p delay:w` | sched/semaphore/sem_tickwait.c:69 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_tickwait_uninterruptible` (semaphore) | `sem:p delay:w` | sched/semaphore/sem_tickwait.c:151 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_timedwait` (semaphore) | `sem:p abstime:p` | sched/semaphore/sem_timedwait.c:78 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_timedwait_uninterruptible` (semaphore) | `sem:p abstime:p` | sched/semaphore/sem_timedwait.c:106 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_clockwait` (semaphore) | `sem:p clockid:w abstime:p` | sched/semaphore/sem_clockwait.c:92 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_clockwait_uninterruptible` (semaphore) | `sem:p clockid:w abstime:p` | sched/semaphore/sem_clockwait.c:186 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_destroy` (semaphore) | `sem:p` | sched/semaphore/sem_destroy.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_reset` (semaphore) | `sem:p count:w` | sched/semaphore/sem_reset.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_get_value` (semaphore) | `sem:p sval:p` | libs/libc/semaphore/sem_getvalue.c:63 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_set_protocol` (semaphore) | `sem:p protocol:w` | sched/semaphore/sem_setprotocol.c:77 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_setprioceiling` (semaphore) | `sem:p prioceiling:w old_ceiling:p` | libs/libc/semaphore/sem_setprioceiling.c:57 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_getprioceiling` (semaphore) | `sem:p prioceiling:p` | libs/libc/semaphore/sem_getprioceiling.c:56 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_close` (semaphore) | `sem:p` | fs/semaphore/sem_close.c:72 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsem_unlink` (semaphore) | `name:p` | fs/semaphore/sem_unlink.c:67 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `down_read` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:110 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `down_read_trylock` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:66 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `up_read` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:159 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `down_write` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:238 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `down_write_trylock` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:205 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `up_write` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:272 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `init_rwsem` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:304 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `destroy_rwsem` (rwlock) | `rwsem:p` | sched/semaphore/sem_rw.c:343 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_init` (rwlock) | `lock:p attr:p` | libs/libc/pthread/pthread_rwlock.c:38 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_destroy` (rwlock) | `lock:p` | libs/libc/pthread/pthread_rwlock.c:63 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_rdlock` (rwlock) | `rw_lock:p` | libs/libc/pthread/pthread_rwlock_rdlock.c:143 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_tryrdlock` (rwlock) | `rw_lock:p` | libs/libc/pthread/pthread_rwlock_rdlock.c:86 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_timedrdlock` (rwlock) | `rw_lock:p ts:p` | libs/libc/pthread/pthread_rwlock_rdlock.c:137 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_clockrdlock` (rwlock) | `rw_lock:p clockid:w ts:p` | libs/libc/pthread/pthread_rwlock_rdlock.c:101 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_wrlock` (rwlock) | `rw_lock:p` | libs/libc/pthread/pthread_rwlock_wrlock.c:152 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_trywrlock` (rwlock) | `rw_lock:p` | libs/libc/pthread/pthread_rwlock_wrlock.c:66 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_timedwrlock` (rwlock) | `rw_lock:p ts:p` | libs/libc/pthread/pthread_rwlock_wrlock.c:146 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_clockwrlock` (rwlock) | `rw_lock:p clockid:w ts:p` | libs/libc/pthread/pthread_rwlock_wrlock.c:88 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_rwlock_unlock` (rwlock) | `rw_lock:p` | libs/libc/pthread/pthread_rwlock.c:76 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_init` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:114 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_destroy` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:151 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_lock` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:244 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_trylock` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:290 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_unlock` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:419 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_timedlock` (mutex) | `mutex:p timeout:w` | libs/libc/misc/lib_mutex.c:384 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_clocklock` (mutex) | `mutex:p clockid:w abstime:p` | libs/libc/misc/lib_mutex.c:331 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_is_locked` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:214 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_is_hold` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:178 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_get_holder` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:196 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_breaklock` (mutex) | `mutex:p locked:p` | libs/libc/misc/lib_mutex.c:479 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_restorelock` (mutex) | `mutex:p locked:w` | libs/libc/misc/lib_mutex.c:513 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmutex_reset` (mutex) | `mutex:p` | libs/libc/misc/lib_mutex.c:453 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_init` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:610 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_destroy` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:632 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_lock` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:738 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_trylock` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:779 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_unlock` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:905 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_timedlock` (mutex) | `rmutex:p timeout:w` | libs/libc/misc/lib_mutex.c:866 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_clocklock` (mutex) | `rmutex:p clockid:w abstime:p` | libs/libc/misc/lib_mutex.c:822 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_is_locked` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:714 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_is_hold` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:658 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_is_recursive` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:677 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_get_holder` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:695 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_breaklock` (mutex) | `rmutex:p count:p` | libs/libc/misc/lib_mutex.c:959 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_restorelock` (mutex) | `rmutex:p count:w` | libs/libc/misc/lib_mutex.c:995 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_init` (mutex) | `mutex:p attr:p` | sched/pthread/pthread_mutexinit.c:57 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_destroy` (mutex) | `mutex:p` | sched/pthread/pthread_mutexdestroy.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_lock` (mutex) | `mutex:p` | libs/libc/pthread/pthread_mutex_lock.c:85 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_trylock` (mutex) | `mutex:p` | sched/pthread/pthread_mutextrylock.c:71 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_unlock` (mutex) | `mutex:p` | sched/pthread/pthread_mutexunlock.c:70 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_timedlock` (mutex) | `mutex:p abs_timeout:p` | sched/pthread/pthread_mutextimedlock.c:80 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_mutex_consistent` (mutex) | `mutex:p` | sched/pthread/pthread_mutexconsistent.c:76 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxrmutex_reset` (mutex) | `rmutex:p` | libs/libc/misc/lib_mutex.c:935 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_spin_init` (spinlock) | `lock:p pshared:w` | libs/libc/pthread/pthread_spinlock.c:90 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_spin_destroy` (spinlock) | `lock:p` | libs/libc/pthread/pthread_spinlock.c:134 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_spin_lock` (spinlock) | `lock:p` | libs/libc/pthread/pthread_spinlock.c:166 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_spin_trylock` (spinlock) | `lock:p` | libs/libc/pthread/pthread_spinlock.c:225 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_spin_unlock` (spinlock) | `lock:p` | libs/libc/pthread/pthread_spinlock.c:291 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_init` (condvar) | `cond:p attr:p` | libs/libc/pthread/pthread_condinit.c:54 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_destroy` (condvar) | `cond:p` | libs/libc/pthread/pthread_conddestroy.c:56 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_wait` (condvar) | `cond:p mutex:p` | sched/pthread/pthread_condwait.c:59 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_timedwait` (condvar) | `cond:p mutex:p abstime:p` | libs/libc/pthread/pthread_condtimedwait.c:54 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_clockwait` (condvar) | `cond:p mutex:p clockid:w abstime:p` | sched/pthread/pthread_condclockwait.c:73 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_signal` (condvar) | `cond:p` | sched/pthread/pthread_condsignal.c:59 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_cond_broadcast` (condvar) | `cond:p` | sched/pthread/pthread_condbroadcast.c:59 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_barrier_init` (barrier) | `barrier:p attr:p count:w` | libs/libc/pthread/pthread_barrierinit.c:74 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_barrier_destroy` (barrier) | `barrier:p` | libs/libc/pthread/pthread_barrierdestroy.c:64 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_barrier_wait` (barrier) | `barrier:p` | libs/libc/pthread/pthread_barrierwait.c:83 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_close` (queue) | `mqdes:w` | fs/mqueue/mq_close.c:129 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_unlink` (queue) | `mq_name:p` | fs/mqueue/mq_unlink.c:237 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_notify` (queue) | `mqdes:w notification:p` | sched/mqueue/mq_notify.c:97 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_getattr` (queue) | `mqdes:w mq_stat:p` | sched/mqueue/mq_getattr.c:103 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_setattr` (queue) | `mqdes:w mq_stat:p oldstat:p` | sched/mqueue/mq_setattr.c:114 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_send` (queue) | `mqdes:w msg:p msglen:w prio:w` | sched/mqueue/mq_send.c:726 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_timedsend` (queue) | `mqdes:w msg:p msglen:w prio:w abstime:p` | sched/mqueue/mq_send.c:584 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_receive` (queue) | `mqdes:w msg:p msglen:w prio:p` | sched/mqueue/mq_receive.c:573 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mq_timedreceive` (queue) | `mqdes:w msg:p msglen:w prio:p abstime:p` | sched/mqueue/mq_receive.c:433 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_close` (queue) | `mqdes:w` | fs/mqueue/mq_close.c:96 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_unlink` (queue) | `mq_name:p` | fs/mqueue/mq_unlink.c:213 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_send` (queue) | `mqdes:w msg:p msglen:w prio:w` | sched/mqueue/mq_send.c:668 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_timedsend` (queue) | `mqdes:w msg:p msglen:w prio:w abstime:p` | sched/mqueue/mq_send.c:516 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_receive` (queue) | `mqdes:w msg:p msglen:w prio:p` | sched/mqueue/mq_receive.c:518 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxmq_timedreceive` (queue) | `mqdes:w msg:p msglen:w prio:p abstime:p` | sched/mqueue/mq_receive.c:367 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_close` (queue) | `mq:p` | fs/mqueue/mq_close.c:68 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_send` (queue) | `mq:p msg:p msglen:w prio:w` | sched/mqueue/mq_send.c:634 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_timedsend` (queue) | `mq:p msg:p msglen:w prio:w abstime:p` | sched/mqueue/mq_send.c:418 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_ticksend` (queue) | `mq:p msg:p msglen:w prio:w ticks:sclock_t` | sched/mqueue/mq_send.c:468 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_receive` (queue) | `mq:p msg:p msglen:w prio:p` | sched/mqueue/mq_receive.c:484 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_timedreceive` (queue) | `mq:p msg:p msglen:w prio:p abstime:p` | sched/mqueue/mq_receive.c:279 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_tickreceive` (queue) | `mq:p msg:p msglen:w prio:p ticks:sclock_t` | sched/mqueue/mq_receive.c:320 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `msgget` (queue) | `key:w msgflg:w` | sched/mqueue/msgget.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `msgctl` (queue) | `msqid:w cmd:w buf:p` | sched/mqueue/msgctl.c:60 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `msgsnd` (queue) | `msqid:w msgp:p msgsz:w msgflg:w` | sched/mqueue/msgsnd.c:160 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `msgrcv` (queue) | `msqid:w msgp:p msgsz:w msgtyp:w msgflg:w` | sched/mqueue/msgrcv.c:190 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pipe2` (queue) | `fd:p flags:w` | drivers/pipes/pipe.c:258 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_pipe` (queue) | `filep:p bufsize:w flags:w` | drivers/pipes/pipe.c:185 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mkfifo` (queue) | `pathname:p mode:w` | libs/libc/misc/lib_mkfifo.c:72 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nx_mkfifo` (queue) | `pathname:p mode:w bufsize:w` | drivers/pipes/fifo.c:100 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_unlink` (queue) | `mq_name:p` | fs/mqueue/mq_unlink.c:102 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_getattr` (queue) | `mq:p mq_stat:p` | sched/mqueue/mq_getattr.c:59 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_setattr` (queue) | `mq:p mq_stat:p oldstat:p` | sched/mqueue/mq_setattr.c:66 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_init` (event) | `event:p events:w` | sched/event/event_init.c:49 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_destroy` (event) | `event:p` | sched/event/event_destroy.c:49 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_reset` (event) | `event:p events:w` | sched/event/event_reset.c:50 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_post` (event) | `event:p events:w eflags:w` | sched/event/event_post.c:85 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_wait` (event) | `event:p events:w eflags:w` | sched/event/event_wait.c:180 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_trywait` (event) | `event:p events:w eflags:w` | sched/event/event_wait.c:210 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_tickwait` (event) | `event:p events:w eflags:w delay:w` | sched/event/event_wait.c:62 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxevent_close` (event) | `event:p` | fs/event/event_close.c:64 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `eventfd` (event) | `count:w flags:w` | fs/vfs/fs_eventfd.c:507 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `eventfd_read` (event) | `fd:w value:p` | libs/libc/eventfd/lib_eventfd.c:35 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `eventfd_write` (event) | `fd:w value:d` | libs/libc/eventfd/lib_eventfd.c:40 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_clockwait` (signal) | `clockid:w flags:w rqtp:p rmtp:p` | sched/signal/sig_timedwait.c:251 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pause` (signal) | `(none)` | sched/signal/sig_pause.c:64 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kill` (signal) | `pid:w signo:w` | sched/signal/sig_kill.c:146 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_kill` (signal) | `pid:w signo:w` | sched/signal/sig_kill.c:78 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigaction` (signal) | `signo:w act:p oact:p` | sched/signal/sig_action.c:429 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_action` (signal) | `signo:w act:p oact:p force:w` | sched/signal/sig_action.c:229 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `signal` (signal) | `signo:w func:p` | libs/libc/signal/sig_signal.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigprocmask` (signal) | `how:w set:p oset:p` | sched/signal/sig_procmask.c:187 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_procmask` (signal) | `how:w set:p oset:p` | sched/signal/sig_procmask.c:90 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_sigmask` (signal) | `how:w set:p oset:p` | sched/pthread/pthread_sigmask.c:67 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigpending` (signal) | `set:p` | sched/signal/sig_pending.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `raise` (signal) | `signo:w` | libs/libc/signal/sig_raise.c:46 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `pthread_kill` (signal) | `thread:w signo:w` | libs/libc/pthread/pthread_kill.c:62 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `tgkill` (signal) | `pid:w tid:w signo:w` | sched/signal/sig_tgkill.c:158 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_tgkill` (signal) | `pid:w tid:w signo:w` | sched/signal/sig_tgkill.c:70 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_notification` (signal) | `pid:w event:p code:w work:p` | sched/signal/sig_notification.c:105 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigwait` (signal) | `set:p sig:p` | libs/libc/signal/sig_wait.c:75 | source only |
| `sigwaitinfo` (signal) | `set:p info:p` | sched/signal/sig_waitinfo.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigtimedwait` (signal) | `set:p info:p timeout:p` | sched/signal/sig_timedwait.c:572 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxsig_timedwait` (signal) | `set:p info:p timeout:p` | sched/signal/sig_timedwait.c:394 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `sigsuspend` (signal) | `set:p` | sched/signal/sig_suspend.c:80 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `signalfd` (signal) | `fd:w mask:p flags:w` | fs/vfs/fs_signalfd.c:331 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wd_start` (timer) | `wdog:p delay:sclock_t wdentry:p arg:w` | sched/wdog/wd_start.c:374 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wd_start_abstick` (timer) | `wdog:p ticks:clock_t wdentry:p arg:w` | sched/wdog/wd_start.c:261 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wd_cancel` (timer) | `wdog:p` | sched/wdog/wd_cancel.c:61 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wd_cancel_irq` (timer) | `wdog:p` | sched/wdog/wd_cancel.c:92 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `wd_gettime` (timer) | `wdog:p` | sched/wdog/wd_gettime.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timer_create` (timer) | `clockid:w evp:p timerid:p` | sched/timer/timer_create.c:158 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timer_settime` (timer) | `timerid:p flags:w value:p ovalue:p` | sched/timer/timer_settime.c:254 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timer_gettime` (timer) | `timerid:p value:p` | sched/timer/timer_gettime.c:73 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timer_delete` (timer) | `timerid:p` | sched/timer/timer_delete.c:65 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timer_getoverrun` (timer) | `timerid:p` | sched/timer/timer_getoverrun.c:78 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `setitimer` (timer) | `which:w value:p ovalue:p` | sched/timer/timer_setitimer.c:89 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `getitimer` (timer) | `which:w value:p` | sched/timer/timer_getitimer.c:71 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `alarm` (timer) | `seconds:w` | libs/libc/unistd/lib_alarm.c:57 | source only |
| `timerfd_create` (timer) | `clockid:w flags:w` | fs/vfs/fs_timerfd.c:434 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timerfd_settime` (timer) | `fd:w flags:w new_value:p old_value:p` | fs/vfs/fs_timerfd.c:486 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `timerfd_gettime` (timer) | `fd:w curr_value:p` | fs/vfs/fs_timerfd.c:620 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue` (timer) | `qid:w work:p worker:p arg:p delay:clock_t` | sched/wqueue/kwork_queue.c:184 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue_wq` (timer) | `wqueue:p work:p worker:p arg:p delay:clock_t` | sched/wqueue/kwork_queue.c:132 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_cancel` (timer) | `qid:w work:p` | sched/wqueue/kwork_cancel.c:125 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_cancel_sync` (timer) | `qid:w work:p` | sched/wqueue/kwork_cancel.c:160 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_cancel_wq` (timer) | `wqueue:p work:p` | sched/wqueue/kwork_cancel.c:130 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_cancel_sync_wq` (timer) | `wqueue:p work:p` | sched/wqueue/kwork_cancel.c:165 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue_create` (timer) | `name:p priority:w stack_addr:p stack_size:w nthreads:w` | sched/wqueue/kwork_thread.c:312 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue_free` (timer) | `wqueue:p` | sched/wqueue/kwork_thread.c:369 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue_priority` (timer) | `qid:w` | sched/wqueue/kwork_thread.c:436 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_queue_priority_wq` (timer) | `wqueue:p` | sched/wqueue/kwork_thread.c:416 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `work_notifier_setup` (timer) | `info:p` | sched/wqueue/kwork_notifier.c:205 | source only |
| `work_notifier_teardown` (timer) | `key:w` | sched/wqueue/kwork_notifier.c:289 | source only |
| `work_notifier_signal` (timer) | `evtype:w qualifier:p` | sched/wqueue/kwork_notifier.c:343 | source only |
| `malloc` (memory) | `size:w` | mm/umm_heap/umm_malloc.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `zalloc` (memory) | `size:w` | mm/umm_heap/umm_zalloc.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `calloc` (memory) | `n:w elem_size:w` | mm/umm_heap/umm_calloc.c:49 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `realloc` (memory) | `oldmem:p size:w` | mm/umm_heap/umm_realloc.c:56 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `memalign` (memory) | `alignment:w size:w` | mm/umm_heap/umm_memalign.c:54 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `free` (memory) | `mem:p` | mm/umm_heap/umm_free.c:49 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `posix_memalign` (memory) | `mem:p align:w size:w` | libs/libc/stdlib/lib_posix_memalign.c:37 | source only |
| `aligned_alloc` (memory) | `align:w size:w` | libs/libc/stdlib/lib_aligned_alloc.c:36 | source only |
| `valloc` (memory) | `size:w` | libs/libc/stdlib/lib_valloc.c:55 | source only |
| `reallocarray` (memory) | `ptr:p nmemb:w size:w` | libs/libc/stdlib/lib_reallocarray.c:65 | source only |
| `malloc_size` (memory) | `mem:p` | mm/umm_heap/umm_malloc_size.c:40 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_malloc` (memory) | `size:w` | mm/kmm_heap/kmm_malloc.c:51 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_zalloc` (memory) | `size:w` | mm/kmm_heap/kmm_zalloc.c:51 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_calloc` (memory) | `n:w elem_size:w` | mm/kmm_heap/kmm_calloc.c:45 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_realloc` (memory) | `oldmem:p newsize:w` | mm/kmm_heap/kmm_realloc.c:52 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_memalign` (memory) | `alignment:w size:w` | mm/kmm_heap/kmm_memalign.c:54 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_free` (memory) | `mem:p` | mm/kmm_heap/kmm_free.c:55 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_malloc` (memory) | `heap:p size:w` | mm/mm_heap/mm_malloc.c:170 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_zalloc` (memory) | `heap:p size:w` | mm/mm_heap/mm_zalloc.c:45 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_calloc` (memory) | `heap:p n:w elem_size:w` | mm/mm_heap/mm_calloc.c:43 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_realloc` (memory) | `heap:p oldmem:p size:w` | mm/mm_heap/mm_realloc.c:68 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_memalign` (memory) | `heap:p alignment:w size:w` | mm/mm_heap/mm_memalign.c:55 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_free` (memory) | `heap:p mem:p` | mm/mm_heap/mm_free.c:232 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_init` (memory) | `pool:p name:p` | mm/mempool/mempool.c:255 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_deinit` (memory) | `pool:p` | mm/mempool/mempool.c:611 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_allocate` (memory) | `pool:p` | mm/mempool/mempool.c:342 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_release` (memory) | `pool:p blk:p` | mm/mempool/mempool.c:424 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_multiple_alloc` (memory) | `mpool:p size:w` | mm/mempool/mempool_multiple.c:535 | source only |
| `mempool_multiple_realloc` (memory) | `mpool:p oldblk:p size:w` | mm/mempool/mempool_multiple.c:578 | source only |
| `mempool_multiple_memalign` (memory) | `mpool:p alignment:w size:w` | mm/mempool/mempool_multiple.c:699 | source only |
| `mempool_multiple_free` (memory) | `mpool:p blk:p` | mm/mempool/mempool_multiple.c:622 | source only |
| `gran_initialize` (memory) | `heapstart:p heapsize:w log2gran:w log2align:w` | mm/mm_gran/mm_graninit.c:96 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gran_alloc` (memory) | `handle:p size:w` | mm/mm_gran/mm_granalloc.c:43 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gran_free` (memory) | `handle:p memory:p size:w` | mm/mm_gran/mm_granfree.c:43 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gran_reserve` (memory) | `handle:p start:w size:w` | mm/mm_gran/mm_granreserve.c:43 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gran_release` (memory) | `handle:p` | mm/mm_gran/mm_granrelease.c:58 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_alloc` (memory) | `throttled:w` | mm/iob/iob_alloc.c:283 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_timedalloc` (memory) | `throttled:w timeout:w` | mm/iob/iob_alloc.c:257 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_tryalloc` (memory) | `throttled:w` | mm/iob/iob_alloc.c:297 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_free` (memory) | `iob:p` | mm/iob/iob_free.c:79 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_navail` (memory) | `throttled:w` | mm/iob/iob_navail.c:47 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kmm_heapmember` (memory) | `mem:p` | mm/kmm_heap/kmm_heapmember.c:55 | nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_initialize` (memory) | `name:p heapstart:p heapsize:w` | mm/mm_heap/mm_initialize.c:233 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_heapmember` (memory) | `heap:p mem:p` | mm/mm_heap/mm_heapmember.c:58 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_malloc_size` (memory) | `heap:p mem:p` | mm/mm_heap/mm_malloc_size.c:40 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mm_uninitialize` (memory) | `heap:p` | mm/mm_heap/mm_initialize.c:370 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `mempool_info` (memory) | `pool:p info:p` | mm/mempool/mempool.c:490 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `gran_info` (memory) | `handle:p info:p` | mm/mm_gran/mm_graninfo.c:486 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_copyin` (memory) | `iob:p src:p len:w offset:w throttled:w` | mm/iob/iob_copyin.c:227 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_copyout` (memory) | `dest:p iob:p len:w offset:w` | mm/iob/iob_copyout.c:51 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_free_chain` (memory) | `iob:p` | mm/iob/iob_free_chain.c:47 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `poll` (io) | `fds:p nfds:w timeout:w` | fs/vfs/fs_poll.c:422 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `epoll_wait` (io) | `epfd:w evs:p maxevents:w timeout:w` | fs/vfs/fs_epoll.c:787 | source only |
| `epoll_pwait` (io) | `epfd:w evs:p maxevents:w timeout:w sigmask:p` | fs/vfs/fs_epoll.c:711 | source only |
| `select` (io) | `nfds:w readfds:p writefds:p exceptfds:p timeout:p` | fs/vfs/fs_select.c:91 | source only |
| `pselect` (io) | `nfds:w readfds:p writefds:p exceptfds:p timeout:p sigmask:p` | sched/signal/sig_pselect.c:66 | source only |
| `ppoll` (io) | `fds:p nfds:w timeout_ts:p sigmask:p` | sched/signal/sig_ppoll.c:69 | source only |
| `epoll_create` (io) | `size:w` | fs/vfs/fs_epoll.c:431 | source only |
| `epoll_create1` (io) | `flags:w` | fs/vfs/fs_epoll.c:447 | source only |
| `epoll_close` (io) | `epfd:w` | fs/vfs/fs_epoll.c:463 | source only |
| `epoll_ctl` (io) | `epfd:w op:w fd:w ev:p` | fs/vfs/fs_epoll.c:479 | source only |
| `irq_attach` (irq) | `irq:w isr:p arg:p` | sched/irq/irq_attach.c:90 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `irq_attach_thread` (irq) | `irq:w isr:p isrthread:p arg:p priority:w stack_size:w` | sched/irq/irq_attach_thread.c:148 | source only |
| `irq_attach_wqueue` (irq) | `irq:w isr:p isrwork:p arg:p priority:w` | sched/irq/irq_attach_wqueue.c:170 | source only |
| `enter_critical_section` (irq) | `(none)` | sched/irq/irq_csection.c:93 | source only |
| `leave_critical_section` (irq) | `flags:w` | sched/irq/irq_csection.c:317 | source only |
| `net_lock` (net) | `(none)` | net/utils/net_lock.c:136 | source only |
| `net_trylock` (net) | `(none)` | net/utils/net_lock.c:158 | source only |
| `net_unlock` (net) | `(none)` | net/utils/net_lock.c:177 | source only |
| `net_sem_wait` (net) | `sem:p` | net/utils/net_lock.c:318 | source only |
| `net_sem_wait_uninterruptible` (net) | `sem:p` | net/utils/net_lock.c:386 | source only |
| `net_sem_timedwait` (net) | `sem:p timeout:w` | net/utils/net_lock.c:236 | source only |
| `net_sem_timedwait_uninterruptible` (net) | `sem:p timeout:w` | net/utils/net_lock.c:365 | source only |
| `net_mutex_lock` (net) | `mutex:p` | net/utils/net_lock.c:343 | source only |
| `net_mutex_timedlock` (net) | `mutex:p timeout:w` | net/utils/net_lock.c:263 | source only |
| `net_ioballoc` (net) | `throttled:w` | net/utils/net_lock.c:463 | source only |
| `net_iobtimedalloc` (net) | `throttled:w timeout:w` | net/utils/net_lock.c:417 | source only |
| `pthread_create` (ENTRY only) | `thread:p attr:p pthread_entry:p arg:p` | libs/libc/pthread/pthread_create.c:88 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nx_pthread_create` (ENTRY only) | `trampoline:p thread:p attr:p entry:p arg:p` | sched/pthread/pthread_create.c:179 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_create` (ENTRY only) | `name:p priority:w stack_size:w entry:p argv:p` | sched/task/task_create.c:217 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_create_with_stack` (ENTRY only) | `name:p priority:w stack_addr:p stack_size:w entry:p argv:p` | sched/task/task_create.c:202 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kthread_create` (ENTRY only) | `name:p priority:w stack_size:w entry:p argv:p` | sched/task/task_create.c:282 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `kthread_create_with_stack` (ENTRY only) | `name:p priority:w stack_addr:p stack_size:w entry:p argv:p` | sched/task/task_create.c:250 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxtask_create` (ENTRY only) | `name:p priority:w stack_addr:p stack_size:w entry:p argv:p envp:p` | sched/task/task_create.c:161 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxthread_create` (ENTRY only) | `name:p ttype:w priority:w stack_addr:p stack_size:w entry:p argv:p envp:p` | sched/task/task_create.c:77 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `nxtask_init` (ENTRY only) | `tcb:p name:p priority:w stack:p stack_size:w entry:p argv:p envp:p actions:p` | sched/task/task_init.c:88 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `task_spawn` (ENTRY only) | `name:p entry:p file_actions:p attr:p argv:p envp:p` | sched/task/task_spawn.c:310 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_timedsend_internal` (layer helper) | `mq:p msg:p msglen:w prio:w abstime:p ticks:sclock_t` | sched/mqueue/mq_send.c:275 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `file_mq_timedreceive_internal` (layer helper) | `mq:p msg:p msglen:w prio:p abstime:p ticks:sclock_t` | sched/mqueue/mq_receive.c:138 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |
| `iob_allocwait` (layer helper) | `throttled:w timeout:w` | mm/iob/iob_alloc.c:153 | nuttx-vehicle-f429-O0, nuttx-vehicle-f429-O2, nuttx-vehicle-qemu-O0, nuttx-vehicle-qemu-O2 |

Services without an API row:

| symbol | reason | definition |
| --- | --- | --- |
| `sem_open` | variadic | libs/libc/semaphore/sem_open.c:81 |
| `nxsem_open` | variadic | fs/semaphore/sem_open.c:94 |
| `mq_open` | variadic | fs/mqueue/mq_open.c:501 |
| `nxmq_open` | variadic | fs/mqueue/mq_open.c:460 |
| `file_mq_open` | variadic | fs/mqueue/mq_open.c:413 |
| `nxevent_open` | variadic | fs/event/event_open.c:84 |
| `sigqueue` | union sigval passed by value | sched/signal/sig_queue.c:144 |
| `nxsig_queue` | union sigval passed by value | sched/signal/sig_queue.c:79 |
| `mallinfo` | aggregate return | mm/umm_heap/umm_mallinfo.c:48 |
| `kmm_mallinfo` | aggregate return | mm/kmm_heap/kmm_mallinfo.c:46 |
| `mm_mallinfo` | aggregate return | mm/mm_heap/mm_mallinfo.c:128 |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `call pthread_yield sched_yield` | `pthread_yield` → `sched_yield` | yes | pthread_yield calls sched_yield at libs/libc/pthread/pthread_yield.c:53 |
| `call clock_gettime nxclock_gettime` | `clock_gettime` → `nxclock_gettime` | yes | clock_gettime calls `nxclock_gettime(clock_id, tp)` at sched/clock/clock_gettime.c:182 |
| `call file_mq_timedsend file_mq_timedsend_internal` | `file_mq_timedsend` → `file_mq_timedsend_internal` | yes | file_mq_timedsend calls `file_mq_timedsend_internal(mq, msg, msglen, prio, abstime, -1)` at sched/mqueue/mq_send.c:422 (ticks -1 appended) |
| `call file_mq_timedreceive file_mq_timedreceive_internal` | `file_mq_timedreceive` → `file_mq_timedreceive_internal` | yes | file_mq_timedreceive calls `file_mq_timedreceive_internal(mq, msg, msglen, prio, abstime, -1)` at sched/mqueue/mq_receive.c:283 (ticks -1 appended) |
| `call nxmq_timedsend file_mq_timedsend_internal` | `nxmq_timedsend` → `file_mq_timedsend_internal` | no | nxmq_timedsend calls `file_mq_timedsend_internal(filep, msg, msglen, prio, abstime, -1)` at sched/mqueue/mq_send.c:528: the descriptor mqdes becomes the file it names (fs_getfilep) |
| `call nxmq_timedreceive file_mq_timedreceive_internal` | `nxmq_timedreceive` → `file_mq_timedreceive_internal` | no | nxmq_timedreceive calls `file_mq_timedreceive_internal(filep, msg, msglen, prio, abstime, -1)` at sched/mqueue/mq_receive.c:380: the descriptor mqdes becomes the file it names (fs_getfilep) |
| `call iob_timedalloc iob_allocwait` | `iob_timedalloc` → `iob_allocwait` | yes | iob_timedalloc calls `iob_allocwait(throttled, timeout)` at mm/iob/iob_alloc.c:271 |

## rtx5

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `osThreadGetName` (thread) | `thread_id:p` | Source/rtx_thread.c:2448 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetId` (thread) | `(none)` | Source/rtx_thread.c:2484 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetState` (thread) | `thread_id:p` | Source/rtx_thread.c:2496 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetStackSize` (thread) | `thread_id:p` | Source/rtx_thread.c:2509 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetStackSpace` (thread) | `thread_id:p` | Source/rtx_thread.c:2522 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadSetPriority` (thread) | `thread_id:p priority:w` | Source/rtx_thread.c:2535 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetPriority` (thread) | `thread_id:p` | Source/rtx_thread.c:2549 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadSuspend` (thread) | `thread_id:p` | Source/rtx_thread.c:2576 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadResume` (thread) | `thread_id:p` | Source/rtx_thread.c:2590 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadDetach` (thread) | `thread_id:p` | Source/rtx_thread.c:2604 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadJoin` (thread) | `thread_id:p` | Source/rtx_thread.c:2618 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadExit` (thread) | `(none)` | Source/rtx_thread.c:2632 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadTerminate` (thread) | `thread_id:p` | Source/rtx_thread.c:2640 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetCount` (thread) | `(none)` | Source/rtx_thread.c:2761 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadEnumerate` (thread) | `thread_array:p array_items:w` | Source/rtx_thread.c:2774 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadSetAffinityMask` (thread) | `thread_id:p affinity_mask:w` | Source/rtx_thread.c:2737 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetAffinityMask` (thread) | `thread_id:p` | Source/rtx_thread.c:2749 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadDetach` (thread) | `thread_id:p` | Source/rtx_thread.c:1502 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadEnumerate` (thread) | `thread_array:p array_items:w` | Source/rtx_thread.c:2129 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadExit` (thread) | `(none)` | Source/rtx_thread.c:1608 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetAffinityMask` (thread) | `thread_id:p` | Source/rtx_thread.c:2090 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetCount` (thread) | `(none)` | Source/rtx_thread.c:2097 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetId` (thread) | `(none)` | Source/rtx_thread.c:1136 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetName` (thread) | `thread_id:p` | Source/rtx_thread.c:1075 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetPriority` (thread) | `thread_id:p` | Source/rtx_thread.c:1266 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetStackSize` (thread) | `thread_id:p` | Source/rtx_thread.c:1166 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetStackSpace` (thread) | `thread_id:p` | Source/rtx_thread.c:1183 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetState` (thread) | `thread_id:p` | Source/rtx_thread.c:1146 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadJoin` (thread) | `thread_id:p` | Source/rtx_thread.c:1547 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadResume` (thread) | `thread_id:p` | Source/rtx_thread.c:1384 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadSetAffinityMask` (thread) | `thread_id:p affinity_mask:w` | Source/rtx_thread.c:2082 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadSetPriority` (thread) | `thread_id:p priority:w` | Source/rtx_thread.c:1221 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadSuspend` (thread) | `thread_id:p` | Source/rtx_thread.c:1314 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadTerminate` (thread) | `thread_id:p` | Source/rtx_thread.c:1654 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osDelay` (scheduler) | `ticks:w` | Source/rtx_delay.c:86 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osDelayUntil` (scheduler) | `ticks:w` | Source/rtx_delay.c:100 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadYield` (scheduler) | `(none)` | Source/rtx_thread.c:2562 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelLock` (scheduler) | `(none)` | Source/rtx_kernel.c:824 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelUnlock` (scheduler) | `(none)` | Source/rtx_kernel.c:838 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelRestoreLock` (scheduler) | `lock:w` | Source/rtx_kernel.c:852 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelSuspend` (scheduler) | `(none)` | Source/rtx_kernel.c:870 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelResume` (scheduler) | `sleep_ticks:w` | Source/rtx_kernel.c:884 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxDelay` (scheduler) | `ticks:w` | Source/rtx_delay.c:33 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxDelayUntil` (scheduler) | `ticks:w` | Source/rtx_delay.c:55 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelLock` (scheduler) | `(none)` | Source/rtx_kernel.c:297 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelRestoreLock` (scheduler) | `lock:w` | Source/rtx_kernel.c:352 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelResume` (scheduler) | `sleep_ticks:w` | Source/rtx_kernel.c:426 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelSuspend` (scheduler) | `(none)` | Source/rtx_kernel.c:394 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelUnlock` (scheduler) | `(none)` | Source/rtx_kernel.c:329 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadYield` (scheduler) | `(none)` | Source/rtx_thread.c:1293 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelInitialize` (kernel) | `(none)` | Source/rtx_kernel.c:770 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetInfo` (kernel) | `version:p id_buf:p id_size:w` | Source/rtx_kernel.c:785 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetState` (kernel) | `(none)` | Source/rtx_kernel.c:798 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelStart` (kernel) | `(none)` | Source/rtx_kernel.c:810 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetTickCount` (kernel) | `(none)` | Source/rtx_kernel.c:927 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetTickFreq` (kernel) | `(none)` | Source/rtx_kernel.c:939 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetSysTimerCount` (kernel) | `(none)` | Source/rtx_kernel.c:951 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelGetSysTimerFreq` (kernel) | `(none)` | Source/rtx_kernel.c:963 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetInfo` (kernel) | `version:p id_buf:p id_size:w` | Source/rtx_kernel.c:222 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetState` (kernel) | `(none)` | Source/rtx_kernel.c:246 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetSysTimerCount` (kernel) | `(none)` | Source/rtx_kernel.c:707 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetSysTimerFreq` (kernel) | `(none)` | Source/rtx_kernel.c:724 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetTickCount` (kernel) | `(none)` | Source/rtx_kernel.c:693 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelGetTickFreq` (kernel) | `(none)` | Source/rtx_kernel.c:700 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelInitialize` (kernel) | `(none)` | Source/rtx_kernel.c:105 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelStart` (kernel) | `(none)` | Source/rtx_kernel.c:254 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadFlagsSet` (thread_flags) | `thread_id:p flags:w` | Source/rtx_thread.c:2787 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadFlagsClear` (thread_flags) | `flags:w` | Source/rtx_thread.c:2800 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadFlagsGet` (thread_flags) | `(none)` | Source/rtx_thread.c:2814 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadFlagsWait` (thread_flags) | `flags:w options:w timeout:w` | Source/rtx_thread.c:2827 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxThreadFlagsSet` (thread_flags) | `thread_id:p flags:w` | Source/rtx_thread.c:2363 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadFlagsClear` (thread_flags) | `flags:w` | Source/rtx_thread.c:2234 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadFlagsGet` (thread_flags) | `(none)` | Source/rtx_thread.c:2263 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadFlagsSet` (thread_flags) | `thread_id:p flags:w` | Source/rtx_thread.c:2176 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadFlagsWait` (thread_flags) | `flags:w options:w timeout:w` | Source/rtx_thread.c:2281 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreNew` (semaphore) | `max_count:w initial_count:w attr:p` | Source/rtx_semaphore.c:575 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreGetName` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:589 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreAcquire` (semaphore) | `semaphore_id:p timeout:w` | Source/rtx_semaphore.c:601 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreRelease` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:614 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreGetCount` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:627 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osSemaphoreDelete` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:639 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxSemaphoreAcquire` (semaphore) | `semaphore_id:p timeout:w` | Source/rtx_semaphore.c:519 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxSemaphoreRelease` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:546 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreAcquire` (semaphore) | `semaphore_id:p timeout:w` | Source/rtx_semaphore.c:352 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreDelete` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:467 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreGetCount` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:450 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreGetName` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:335 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreNew` (semaphore) | `max_count:w initial_count:w attr:p` | Source/rtx_semaphore.c:217 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxSemaphoreRelease` (semaphore) | `semaphore_id:p` | Source/rtx_semaphore.c:403 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexNew` (mutex) | `attr:p` | Source/rtx_mutex.c:628 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexGetName` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:642 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexAcquire` (mutex) | `mutex_id:p timeout:w` | Source/rtx_mutex.c:654 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexRelease` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:668 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexGetOwner` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:682 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMutexDelete` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:695 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexAcquire` (mutex) | `mutex_id:p timeout:w` | Source/rtx_mutex.c:379 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexDelete` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:580 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexGetName` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:362 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexGetOwner` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:556 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexNew` (mutex) | `attr:p` | Source/rtx_mutex.c:255 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMutexRelease` (mutex) | `mutex_id:p` | Source/rtx_mutex.c:464 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueNew` (queue) | `msg_count:w msg_size:w attr:p` | Source/rtx_msgqueue.c:978 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGetName` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:992 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueuePut` (queue) | `mq_id:p msg_ptr:p msg_prio:w timeout:w` | Source/rtx_msgqueue.c:1004 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGet` (queue) | `mq_id:p msg_ptr:p msg_prio:p timeout:w` | Source/rtx_msgqueue.c:1017 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGetCapacity` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1030 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGetMsgSize` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1042 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGetCount` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1054 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueGetSpace` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1066 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueReset` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1078 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMessageQueueDelete` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:1092 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxMessageQueueGet` (queue) | `mq_id:p msg_ptr:p msg_prio:p timeout:w` | Source/rtx_msgqueue.c:922 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxMessageQueuePut` (queue) | `mq_id:p msg_ptr:p msg_prio:w timeout:w` | Source/rtx_msgqueue.c:881 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueDelete` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:825 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGet` (queue) | `mq_id:p msg_ptr:p msg_prio:p timeout:w` | Source/rtx_msgqueue.c:601 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGetCapacity` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:685 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGetCount` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:719 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGetMsgSize` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:702 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGetName` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:504 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueGetSpace` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:736 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueNew` (queue) | `msg_count:w msg_size:w attr:p` | Source/rtx_msgqueue.c:331 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueuePut` (queue) | `mq_id:p msg_ptr:p msg_prio:w timeout:w` | Source/rtx_msgqueue.c:521 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMessageQueueReset` (queue) | `mq_id:p` | Source/rtx_msgqueue.c:753 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsNew` (event) | `attr:p` | Source/rtx_evflags.c:649 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsGetName` (event) | `ef_id:p` | Source/rtx_evflags.c:663 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsSet` (event) | `ef_id:p flags:w` | Source/rtx_evflags.c:675 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsClear` (event) | `ef_id:p flags:w` | Source/rtx_evflags.c:688 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsGet` (event) | `ef_id:p` | Source/rtx_evflags.c:701 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsWait` (event) | `ef_id:p flags:w options:w timeout:w` | Source/rtx_evflags.c:713 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osEventFlagsDelete` (event) | `ef_id:p` | Source/rtx_evflags.c:726 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxEventFlagsSet` (event) | `ef_id:p flags:w` | Source/rtx_evflags.c:595 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxEventFlagsWait` (event) | `ef_id:p flags:w options:w timeout:w` | Source/rtx_evflags.c:621 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsClear` (event) | `ef_id:p flags:w` | Source/rtx_evflags.c:435 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsDelete` (event) | `ef_id:p` | Source/rtx_evflags.c:542 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsGet` (event) | `ef_id:p` | Source/rtx_evflags.c:471 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsGetName` (event) | `ef_id:p` | Source/rtx_evflags.c:363 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsNew` (event) | `attr:p` | Source/rtx_evflags.c:253 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsSet` (event) | `ef_id:p flags:w` | Source/rtx_evflags.c:380 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxEventFlagsWait` (event) | `ef_id:p flags:w options:w timeout:w` | Source/rtx_evflags.c:488 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolNew` (memory) | `block_count:w block_size:w attr:p` | Source/rtx_mempool.c:738 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolGetName` (memory) | `mp_id:p` | Source/rtx_mempool.c:752 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolAlloc` (memory) | `mp_id:p timeout:w` | Source/rtx_mempool.c:764 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolFree` (memory) | `mp_id:p block:p` | Source/rtx_mempool.c:777 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolGetCapacity` (memory) | `mp_id:p` | Source/rtx_mempool.c:790 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolGetBlockSize` (memory) | `mp_id:p` | Source/rtx_mempool.c:802 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolGetCount` (memory) | `mp_id:p` | Source/rtx_mempool.c:814 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolGetSpace` (memory) | `mp_id:p` | Source/rtx_mempool.c:826 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osMemoryPoolDelete` (memory) | `mp_id:p` | Source/rtx_mempool.c:838 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxMemoryPoolAlloc` (memory) | `mp_id:p timeout:w` | Source/rtx_mempool.c:685 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `isrRtxMemoryPoolFree` (memory) | `mp_id:p block:p` | Source/rtx_mempool.c:710 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolAlloc` (memory) | `mp_id:p timeout:w` | Source/rtx_mempool.c:464 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolDelete` (memory) | `mp_id:p` | Source/rtx_mempool.c:630 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolFree` (memory) | `mp_id:p block:p` | Source/rtx_mempool.c:513 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolGetBlockSize` (memory) | `mp_id:p` | Source/rtx_mempool.c:579 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolGetCapacity` (memory) | `mp_id:p` | Source/rtx_mempool.c:562 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolGetCount` (memory) | `mp_id:p` | Source/rtx_mempool.c:596 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolGetName` (memory) | `mp_id:p` | Source/rtx_mempool.c:447 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolGetSpace` (memory) | `mp_id:p` | Source/rtx_mempool.c:613 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxMemoryPoolNew` (memory) | `block_count:w block_size:w attr:p` | Source/rtx_mempool.c:276 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerNew` (timer) | `func:p type:w argument:p attr:p` | Source/rtx_timer.c:555 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerGetName` (timer) | `timer_id:p` | Source/rtx_timer.c:569 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerStart` (timer) | `timer_id:p ticks:w` | Source/rtx_timer.c:581 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerStop` (timer) | `timer_id:p` | Source/rtx_timer.c:595 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerIsRunning` (timer) | `timer_id:p` | Source/rtx_timer.c:609 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osTimerDelete` (timer) | `timer_id:p` | Source/rtx_timer.c:622 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadFeedWatchdog` (timer) | `ticks:w` | Source/rtx_thread.c:2654 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadFeedWatchdog` (timer) | `ticks:w` | Source/rtx_thread.c:1746 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerDelete` (timer) | `timer_id:p` | Source/rtx_timer.c:508 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerGetName` (timer) | `timer_id:p` | Source/rtx_timer.c:378 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerIsRunning` (timer) | `timer_id:p` | Source/rtx_timer.c:484 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerNew` (timer) | `func:p type:w argument:p attr:p` | Source/rtx_timer.c:256 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerStart` (timer) | `timer_id:p ticks:w` | Source/rtx_timer.c:395 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxTimerStop` (timer) | `timer_id:p` | Source/rtx_timer.c:442 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelProtect` (safety) | `safety_class:w` | Source/rtx_kernel.c:895 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osKernelDestroyClass` (safety) | `safety_class:w mode:w` | Source/rtx_kernel.c:909 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetClass` (safety) | `thread_id:p` | Source/rtx_thread.c:2460 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadGetZone` (safety) | `thread_id:p` | Source/rtx_thread.c:2472 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadProtectPrivileged` (safety) | `(none)` | Source/rtx_thread.c:2668 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadSuspendClass` (safety) | `safety_class:w mode:w` | Source/rtx_thread.c:2682 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadResumeClass` (safety) | `safety_class:w mode:w` | Source/rtx_thread.c:2700 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadTerminateZone` (safety) | `zone:w` | Source/rtx_thread.c:2718 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osFaultResume` (safety) | `(none)` | Source/GCC/irq_armv7m.S:270 (assembly, under RTX_SAFETY_FEATURES); declared at CMSIS_6 CMSIS/RTOS2/Include/cmsis_os2.h:875 | declaration DIE in rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelDestroyClass` (safety) | `safety_class:w mode:w` | Source/rtx_kernel.c:553 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxKernelProtect` (safety) | `safety_class:w` | Source/rtx_kernel.c:496 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetClass` (safety) | `thread_id:p` | Source/rtx_thread.c:1092 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadGetZone` (safety) | `thread_id:p` | Source/rtx_thread.c:1114 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadProtectPrivileged` (safety) | `(none)` | Source/rtx_thread.c:1772 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadResumeClass` (safety) | `safety_class:w mode:w` | Source/rtx_thread.c:1897 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadSuspendClass` (safety) | `safety_class:w mode:w` | Source/rtx_thread.c:1794 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadTerminateZone` (safety) | `zone:w` | Source/rtx_thread.c:1968 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osThreadNew` (ENTRY only) | `func:p argument:p attr:p` | Source/rtx_thread.c:2434 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `svcRtxThreadNew` (ENTRY only) | `func:p argument:p attr:p` | Source/rtx_thread.c:736 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `ThreadFlagsCheck` (layer helper) | `thread:p flags:w options:w` | Source/rtx_thread.c:106 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `EventFlagsCheck` (layer helper) | `ef:p flags:w options:w` | Source/rtx_evflags.c:96 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |
| `osRtxThreadWatchdogInsert` (layer helper) | `thread:p ticks:w` | Source/rtx_thread.c:608 | rtx5-vehicle-O0, rtx5-vehicle-O2, rtx5-vehicle-lto-O2 |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `trap osDelay svcRtxDelay` | `osDelay` → `svcRtxDelay` | yes | osDelay traps through __svcDelay at Source/rtx_delay.c:94; Source/rtx_delay.c:78 binds __svcDelay to svcRtxDelay |
| `trap osDelayUntil svcRtxDelayUntil` | `osDelayUntil` → `svcRtxDelayUntil` | yes | osDelayUntil traps through __svcDelayUntil at Source/rtx_delay.c:108; Source/rtx_delay.c:79 binds __svcDelayUntil to svcRtxDelayUntil |
| `trap osEventFlagsClear svcRtxEventFlagsClear` | `osEventFlagsClear` → `svcRtxEventFlagsClear` | yes | osEventFlagsClear traps through __svcEventFlagsClear at Source/rtx_evflags.c:695; Source/rtx_evflags.c:583 binds __svcEventFlagsClear to svcRtxEventFlagsClear |
| `trap osEventFlagsDelete svcRtxEventFlagsDelete` | `osEventFlagsDelete` → `svcRtxEventFlagsDelete` | yes | osEventFlagsDelete traps through __svcEventFlagsDelete at Source/rtx_evflags.c:734; Source/rtx_evflags.c:586 binds __svcEventFlagsDelete to svcRtxEventFlagsDelete |
| `trap osEventFlagsGet svcRtxEventFlagsGet` | `osEventFlagsGet` → `svcRtxEventFlagsGet` | yes | osEventFlagsGet traps through __svcEventFlagsGet at Source/rtx_evflags.c:707; Source/rtx_evflags.c:584 binds __svcEventFlagsGet to svcRtxEventFlagsGet |
| `trap osEventFlagsGetName svcRtxEventFlagsGetName` | `osEventFlagsGetName` → `svcRtxEventFlagsGetName` | yes | osEventFlagsGetName traps through __svcEventFlagsGetName at Source/rtx_evflags.c:669; Source/rtx_evflags.c:581 binds __svcEventFlagsGetName to svcRtxEventFlagsGetName |
| `trap osEventFlagsNew svcRtxEventFlagsNew` | `osEventFlagsNew` → `svcRtxEventFlagsNew` | yes | osEventFlagsNew traps through __svcEventFlagsNew at Source/rtx_evflags.c:657; Source/rtx_evflags.c:580 binds __svcEventFlagsNew to svcRtxEventFlagsNew |
| `trap osEventFlagsSet svcRtxEventFlagsSet` | `osEventFlagsSet` → `svcRtxEventFlagsSet` | yes | osEventFlagsSet traps through __svcEventFlagsSet at Source/rtx_evflags.c:682; Source/rtx_evflags.c:582 binds __svcEventFlagsSet to svcRtxEventFlagsSet |
| `trap osEventFlagsWait svcRtxEventFlagsWait` | `osEventFlagsWait` → `svcRtxEventFlagsWait` | yes | osEventFlagsWait traps through __svcEventFlagsWait at Source/rtx_evflags.c:720; Source/rtx_evflags.c:585 binds __svcEventFlagsWait to svcRtxEventFlagsWait |
| `trap osKernelDestroyClass svcRtxKernelDestroyClass` | `osKernelDestroyClass` → `svcRtxKernelDestroyClass` | yes | osKernelDestroyClass traps through __svcKernelDestroyClass at Source/rtx_kernel.c:921; Source/rtx_kernel.c:741 binds __svcKernelDestroyClass to svcRtxKernelDestroyClass |
| `trap osKernelGetInfo svcRtxKernelGetInfo` | `osKernelGetInfo` → `svcRtxKernelGetInfo` | yes | osKernelGetInfo traps through __svcKernelGetInfo at Source/rtx_kernel.c:792; Source/rtx_kernel.c:733 binds __svcKernelGetInfo to svcRtxKernelGetInfo |
| `trap osKernelGetState svcRtxKernelGetState` | `osKernelGetState` → `svcRtxKernelGetState` | yes | osKernelGetState traps through __svcKernelGetState at Source/rtx_kernel.c:804; Source/rtx_kernel.c:742 binds __svcKernelGetState to svcRtxKernelGetState |
| `trap osKernelGetSysTimerCount svcRtxKernelGetSysTimerCount` | `osKernelGetSysTimerCount` → `svcRtxKernelGetSysTimerCount` | yes | osKernelGetSysTimerCount traps through __svcKernelGetSysTimerCount at Source/rtx_kernel.c:957; Source/rtx_kernel.c:745 binds __svcKernelGetSysTimerCount to svcRtxKernelGetSysTimerCount |
| `trap osKernelGetSysTimerFreq svcRtxKernelGetSysTimerFreq` | `osKernelGetSysTimerFreq` → `svcRtxKernelGetSysTimerFreq` | yes | osKernelGetSysTimerFreq traps through __svcKernelGetSysTimerFreq at Source/rtx_kernel.c:969; Source/rtx_kernel.c:746 binds __svcKernelGetSysTimerFreq to svcRtxKernelGetSysTimerFreq |
| `trap osKernelGetTickCount svcRtxKernelGetTickCount` | `osKernelGetTickCount` → `svcRtxKernelGetTickCount` | yes | osKernelGetTickCount traps through __svcKernelGetTickCount at Source/rtx_kernel.c:933; Source/rtx_kernel.c:743 binds __svcKernelGetTickCount to svcRtxKernelGetTickCount |
| `trap osKernelGetTickFreq svcRtxKernelGetTickFreq` | `osKernelGetTickFreq` → `svcRtxKernelGetTickFreq` | yes | osKernelGetTickFreq traps through __svcKernelGetTickFreq at Source/rtx_kernel.c:945; Source/rtx_kernel.c:744 binds __svcKernelGetTickFreq to svcRtxKernelGetTickFreq |
| `trap osKernelInitialize svcRtxKernelInitialize` | `osKernelInitialize` → `svcRtxKernelInitialize` | yes | osKernelInitialize traps through __svcKernelInitialize at Source/rtx_kernel.c:779; Source/rtx_kernel.c:732 binds __svcKernelInitialize to svcRtxKernelInitialize |
| `trap osKernelLock svcRtxKernelLock` | `osKernelLock` → `svcRtxKernelLock` | yes | osKernelLock traps through __svcKernelLock at Source/rtx_kernel.c:832; Source/rtx_kernel.c:735 binds __svcKernelLock to svcRtxKernelLock |
| `trap osKernelProtect svcRtxKernelProtect` | `osKernelProtect` → `svcRtxKernelProtect` | yes | osKernelProtect traps through __svcKernelProtect at Source/rtx_kernel.c:903; Source/rtx_kernel.c:740 binds __svcKernelProtect to svcRtxKernelProtect |
| `trap osKernelRestoreLock svcRtxKernelRestoreLock` | `osKernelRestoreLock` → `svcRtxKernelRestoreLock` | yes | osKernelRestoreLock traps through __svcKernelRestoreLock at Source/rtx_kernel.c:864; Source/rtx_kernel.c:737 binds __svcKernelRestoreLock to svcRtxKernelRestoreLock |
| `trap osKernelResume svcRtxKernelResume` | `osKernelResume` → `svcRtxKernelResume` | yes | osKernelResume traps through __svcKernelResume at Source/rtx_kernel.c:890; Source/rtx_kernel.c:739 binds __svcKernelResume to svcRtxKernelResume |
| `trap osKernelStart svcRtxKernelStart` | `osKernelStart` → `svcRtxKernelStart` | yes | osKernelStart traps through __svcKernelStart at Source/rtx_kernel.c:818; Source/rtx_kernel.c:734 binds __svcKernelStart to svcRtxKernelStart |
| `trap osKernelSuspend svcRtxKernelSuspend` | `osKernelSuspend` → `svcRtxKernelSuspend` | yes | osKernelSuspend traps through __svcKernelSuspend at Source/rtx_kernel.c:878; Source/rtx_kernel.c:738 binds __svcKernelSuspend to svcRtxKernelSuspend |
| `trap osKernelUnlock svcRtxKernelUnlock` | `osKernelUnlock` → `svcRtxKernelUnlock` | yes | osKernelUnlock traps through __svcKernelUnlock at Source/rtx_kernel.c:846; Source/rtx_kernel.c:736 binds __svcKernelUnlock to svcRtxKernelUnlock |
| `trap osMemoryPoolAlloc svcRtxMemoryPoolAlloc` | `osMemoryPoolAlloc` → `svcRtxMemoryPoolAlloc` | yes | osMemoryPoolAlloc traps through __svcMemoryPoolAlloc at Source/rtx_mempool.c:771; Source/rtx_mempool.c:670 binds __svcMemoryPoolAlloc to svcRtxMemoryPoolAlloc |
| `trap osMemoryPoolDelete svcRtxMemoryPoolDelete` | `osMemoryPoolDelete` → `svcRtxMemoryPoolDelete` | yes | osMemoryPoolDelete traps through __svcMemoryPoolDelete at Source/rtx_mempool.c:846; Source/rtx_mempool.c:676 binds __svcMemoryPoolDelete to svcRtxMemoryPoolDelete |
| `trap osMemoryPoolFree svcRtxMemoryPoolFree` | `osMemoryPoolFree` → `svcRtxMemoryPoolFree` | yes | osMemoryPoolFree traps through __svcMemoryPoolFree at Source/rtx_mempool.c:784; Source/rtx_mempool.c:671 binds __svcMemoryPoolFree to svcRtxMemoryPoolFree |
| `trap osMemoryPoolGetBlockSize svcRtxMemoryPoolGetBlockSize` | `osMemoryPoolGetBlockSize` → `svcRtxMemoryPoolGetBlockSize` | yes | osMemoryPoolGetBlockSize traps through __svcMemoryPoolGetBlockSize at Source/rtx_mempool.c:808; Source/rtx_mempool.c:673 binds __svcMemoryPoolGetBlockSize to svcRtxMemoryPoolGetBlockSize |
| `trap osMemoryPoolGetCapacity svcRtxMemoryPoolGetCapacity` | `osMemoryPoolGetCapacity` → `svcRtxMemoryPoolGetCapacity` | yes | osMemoryPoolGetCapacity traps through __svcMemoryPoolGetCapacity at Source/rtx_mempool.c:796; Source/rtx_mempool.c:672 binds __svcMemoryPoolGetCapacity to svcRtxMemoryPoolGetCapacity |
| `trap osMemoryPoolGetCount svcRtxMemoryPoolGetCount` | `osMemoryPoolGetCount` → `svcRtxMemoryPoolGetCount` | yes | osMemoryPoolGetCount traps through __svcMemoryPoolGetCount at Source/rtx_mempool.c:820; Source/rtx_mempool.c:674 binds __svcMemoryPoolGetCount to svcRtxMemoryPoolGetCount |
| `trap osMemoryPoolGetName svcRtxMemoryPoolGetName` | `osMemoryPoolGetName` → `svcRtxMemoryPoolGetName` | yes | osMemoryPoolGetName traps through __svcMemoryPoolGetName at Source/rtx_mempool.c:758; Source/rtx_mempool.c:669 binds __svcMemoryPoolGetName to svcRtxMemoryPoolGetName |
| `trap osMemoryPoolGetSpace svcRtxMemoryPoolGetSpace` | `osMemoryPoolGetSpace` → `svcRtxMemoryPoolGetSpace` | yes | osMemoryPoolGetSpace traps through __svcMemoryPoolGetSpace at Source/rtx_mempool.c:832; Source/rtx_mempool.c:675 binds __svcMemoryPoolGetSpace to svcRtxMemoryPoolGetSpace |
| `trap osMemoryPoolNew svcRtxMemoryPoolNew` | `osMemoryPoolNew` → `svcRtxMemoryPoolNew` | yes | osMemoryPoolNew traps through __svcMemoryPoolNew at Source/rtx_mempool.c:746; Source/rtx_mempool.c:668 binds __svcMemoryPoolNew to svcRtxMemoryPoolNew |
| `trap osMessageQueueDelete svcRtxMessageQueueDelete` | `osMessageQueueDelete` → `svcRtxMessageQueueDelete` | yes | osMessageQueueDelete traps through __svcMessageQueueDelete at Source/rtx_msgqueue.c:1100; Source/rtx_msgqueue.c:872 binds __svcMessageQueueDelete to svcRtxMessageQueueDelete |
| `trap osMessageQueueGet svcRtxMessageQueueGet` | `osMessageQueueGet` → `svcRtxMessageQueueGet` | yes | osMessageQueueGet traps through __svcMessageQueueGet at Source/rtx_msgqueue.c:1024; Source/rtx_msgqueue.c:866 binds __svcMessageQueueGet to svcRtxMessageQueueGet |
| `trap osMessageQueueGetCapacity svcRtxMessageQueueGetCapacity` | `osMessageQueueGetCapacity` → `svcRtxMessageQueueGetCapacity` | yes | osMessageQueueGetCapacity traps through __svcMessageQueueGetCapacity at Source/rtx_msgqueue.c:1036; Source/rtx_msgqueue.c:867 binds __svcMessageQueueGetCapacity to svcRtxMessageQueueGetCapacity |
| `trap osMessageQueueGetCount svcRtxMessageQueueGetCount` | `osMessageQueueGetCount` → `svcRtxMessageQueueGetCount` | yes | osMessageQueueGetCount traps through __svcMessageQueueGetCount at Source/rtx_msgqueue.c:1060; Source/rtx_msgqueue.c:869 binds __svcMessageQueueGetCount to svcRtxMessageQueueGetCount |
| `trap osMessageQueueGetMsgSize svcRtxMessageQueueGetMsgSize` | `osMessageQueueGetMsgSize` → `svcRtxMessageQueueGetMsgSize` | yes | osMessageQueueGetMsgSize traps through __svcMessageQueueGetMsgSize at Source/rtx_msgqueue.c:1048; Source/rtx_msgqueue.c:868 binds __svcMessageQueueGetMsgSize to svcRtxMessageQueueGetMsgSize |
| `trap osMessageQueueGetName svcRtxMessageQueueGetName` | `osMessageQueueGetName` → `svcRtxMessageQueueGetName` | yes | osMessageQueueGetName traps through __svcMessageQueueGetName at Source/rtx_msgqueue.c:998; Source/rtx_msgqueue.c:864 binds __svcMessageQueueGetName to svcRtxMessageQueueGetName |
| `trap osMessageQueueGetSpace svcRtxMessageQueueGetSpace` | `osMessageQueueGetSpace` → `svcRtxMessageQueueGetSpace` | yes | osMessageQueueGetSpace traps through __svcMessageQueueGetSpace at Source/rtx_msgqueue.c:1072; Source/rtx_msgqueue.c:870 binds __svcMessageQueueGetSpace to svcRtxMessageQueueGetSpace |
| `trap osMessageQueueNew svcRtxMessageQueueNew` | `osMessageQueueNew` → `svcRtxMessageQueueNew` | yes | osMessageQueueNew traps through __svcMessageQueueNew at Source/rtx_msgqueue.c:986; Source/rtx_msgqueue.c:863 binds __svcMessageQueueNew to svcRtxMessageQueueNew |
| `trap osMessageQueuePut svcRtxMessageQueuePut` | `osMessageQueuePut` → `svcRtxMessageQueuePut` | yes | osMessageQueuePut traps through __svcMessageQueuePut at Source/rtx_msgqueue.c:1011; Source/rtx_msgqueue.c:865 binds __svcMessageQueuePut to svcRtxMessageQueuePut |
| `trap osMessageQueueReset svcRtxMessageQueueReset` | `osMessageQueueReset` → `svcRtxMessageQueueReset` | yes | osMessageQueueReset traps through __svcMessageQueueReset at Source/rtx_msgqueue.c:1086; Source/rtx_msgqueue.c:871 binds __svcMessageQueueReset to svcRtxMessageQueueReset |
| `trap osMutexAcquire svcRtxMutexAcquire` | `osMutexAcquire` → `svcRtxMutexAcquire` | yes | osMutexAcquire traps through __svcMutexAcquire at Source/rtx_mutex.c:662; Source/rtx_mutex.c:618 binds __svcMutexAcquire to svcRtxMutexAcquire |
| `trap osMutexDelete svcRtxMutexDelete` | `osMutexDelete` → `svcRtxMutexDelete` | yes | osMutexDelete traps through __svcMutexDelete at Source/rtx_mutex.c:703; Source/rtx_mutex.c:621 binds __svcMutexDelete to svcRtxMutexDelete |
| `trap osMutexGetName svcRtxMutexGetName` | `osMutexGetName` → `svcRtxMutexGetName` | yes | osMutexGetName traps through __svcMutexGetName at Source/rtx_mutex.c:648; Source/rtx_mutex.c:617 binds __svcMutexGetName to svcRtxMutexGetName |
| `trap osMutexGetOwner svcRtxMutexGetOwner` | `osMutexGetOwner` → `svcRtxMutexGetOwner` | yes | osMutexGetOwner traps through __svcMutexGetOwner at Source/rtx_mutex.c:689; Source/rtx_mutex.c:620 binds __svcMutexGetOwner to svcRtxMutexGetOwner |
| `trap osMutexNew svcRtxMutexNew` | `osMutexNew` → `svcRtxMutexNew` | yes | osMutexNew traps through __svcMutexNew at Source/rtx_mutex.c:636; Source/rtx_mutex.c:616 binds __svcMutexNew to svcRtxMutexNew |
| `trap osMutexRelease svcRtxMutexRelease` | `osMutexRelease` → `svcRtxMutexRelease` | yes | osMutexRelease traps through __svcMutexRelease at Source/rtx_mutex.c:676; Source/rtx_mutex.c:619 binds __svcMutexRelease to svcRtxMutexRelease |
| `trap osSemaphoreAcquire svcRtxSemaphoreAcquire` | `osSemaphoreAcquire` → `svcRtxSemaphoreAcquire` | yes | osSemaphoreAcquire traps through __svcSemaphoreAcquire at Source/rtx_semaphore.c:608; Source/rtx_semaphore.c:507 binds __svcSemaphoreAcquire to svcRtxSemaphoreAcquire |
| `trap osSemaphoreDelete svcRtxSemaphoreDelete` | `osSemaphoreDelete` → `svcRtxSemaphoreDelete` | yes | osSemaphoreDelete traps through __svcSemaphoreDelete at Source/rtx_semaphore.c:647; Source/rtx_semaphore.c:510 binds __svcSemaphoreDelete to svcRtxSemaphoreDelete |
| `trap osSemaphoreGetCount svcRtxSemaphoreGetCount` | `osSemaphoreGetCount` → `svcRtxSemaphoreGetCount` | yes | osSemaphoreGetCount traps through __svcSemaphoreGetCount at Source/rtx_semaphore.c:633; Source/rtx_semaphore.c:509 binds __svcSemaphoreGetCount to svcRtxSemaphoreGetCount |
| `trap osSemaphoreGetName svcRtxSemaphoreGetName` | `osSemaphoreGetName` → `svcRtxSemaphoreGetName` | yes | osSemaphoreGetName traps through __svcSemaphoreGetName at Source/rtx_semaphore.c:595; Source/rtx_semaphore.c:506 binds __svcSemaphoreGetName to svcRtxSemaphoreGetName |
| `trap osSemaphoreNew svcRtxSemaphoreNew` | `osSemaphoreNew` → `svcRtxSemaphoreNew` | yes | osSemaphoreNew traps through __svcSemaphoreNew at Source/rtx_semaphore.c:583; Source/rtx_semaphore.c:505 binds __svcSemaphoreNew to svcRtxSemaphoreNew |
| `trap osSemaphoreRelease svcRtxSemaphoreRelease` | `osSemaphoreRelease` → `svcRtxSemaphoreRelease` | yes | osSemaphoreRelease traps through __svcSemaphoreRelease at Source/rtx_semaphore.c:621; Source/rtx_semaphore.c:508 binds __svcSemaphoreRelease to svcRtxSemaphoreRelease |
| `trap osThreadDetach svcRtxThreadDetach` | `osThreadDetach` → `svcRtxThreadDetach` | yes | osThreadDetach traps through __svcThreadDetach at Source/rtx_thread.c:2612; Source/rtx_thread.c:2339 binds __svcThreadDetach to svcRtxThreadDetach |
| `trap osThreadEnumerate svcRtxThreadEnumerate` | `osThreadEnumerate` → `svcRtxThreadEnumerate` | yes | osThreadEnumerate traps through __svcThreadEnumerate at Source/rtx_thread.c:2781; Source/rtx_thread.c:2350 binds __svcThreadEnumerate to svcRtxThreadEnumerate |
| `trap osThreadExit svcRtxThreadExit` | `osThreadExit` → `svcRtxThreadExit` | yes | osThreadExit traps through __svcThreadExit at Source/rtx_thread.c:2634; Source/rtx_thread.c:2341 binds __svcThreadExit to svcRtxThreadExit |
| `trap osThreadFeedWatchdog svcRtxThreadFeedWatchdog` | `osThreadFeedWatchdog` → `svcRtxThreadFeedWatchdog` | yes | osThreadFeedWatchdog traps through __svcThreadFeedWatchdog at Source/rtx_thread.c:2662; Source/rtx_thread.c:2343 binds __svcThreadFeedWatchdog to svcRtxThreadFeedWatchdog |
| `trap osThreadFlagsClear svcRtxThreadFlagsClear` | `osThreadFlagsClear` → `svcRtxThreadFlagsClear` | yes | osThreadFlagsClear traps through __svcThreadFlagsClear at Source/rtx_thread.c:2808; Source/rtx_thread.c:2352 binds __svcThreadFlagsClear to svcRtxThreadFlagsClear |
| `trap osThreadFlagsGet svcRtxThreadFlagsGet` | `osThreadFlagsGet` → `svcRtxThreadFlagsGet` | yes | osThreadFlagsGet traps through __svcThreadFlagsGet at Source/rtx_thread.c:2821; Source/rtx_thread.c:2353 binds __svcThreadFlagsGet to svcRtxThreadFlagsGet |
| `trap osThreadFlagsSet svcRtxThreadFlagsSet` | `osThreadFlagsSet` → `svcRtxThreadFlagsSet` | yes | osThreadFlagsSet traps through __svcThreadFlagsSet at Source/rtx_thread.c:2794; Source/rtx_thread.c:2351 binds __svcThreadFlagsSet to svcRtxThreadFlagsSet |
| `trap osThreadFlagsWait svcRtxThreadFlagsWait` | `osThreadFlagsWait` → `svcRtxThreadFlagsWait` | yes | osThreadFlagsWait traps through __svcThreadFlagsWait at Source/rtx_thread.c:2835; Source/rtx_thread.c:2354 binds __svcThreadFlagsWait to svcRtxThreadFlagsWait |
| `trap osThreadGetAffinityMask svcRtxThreadGetAffinityMask` | `osThreadGetAffinityMask` → `svcRtxThreadGetAffinityMask` | yes | osThreadGetAffinityMask traps through __svcThreadGetAffinityMask at Source/rtx_thread.c:2755; Source/rtx_thread.c:2348 binds __svcThreadGetAffinityMask to svcRtxThreadGetAffinityMask |
| `trap osThreadGetClass svcRtxThreadGetClass` | `osThreadGetClass` → `svcRtxThreadGetClass` | yes | osThreadGetClass traps through __svcThreadGetClass at Source/rtx_thread.c:2466; Source/rtx_thread.c:2328 binds __svcThreadGetClass to svcRtxThreadGetClass |
| `trap osThreadGetCount svcRtxThreadGetCount` | `osThreadGetCount` → `svcRtxThreadGetCount` | yes | osThreadGetCount traps through __svcThreadGetCount at Source/rtx_thread.c:2768; Source/rtx_thread.c:2349 binds __svcThreadGetCount to svcRtxThreadGetCount |
| `trap osThreadGetId svcRtxThreadGetId` | `osThreadGetId` → `svcRtxThreadGetId` | yes | osThreadGetId traps through __svcThreadGetId at Source/rtx_thread.c:2490; Source/rtx_thread.c:2330 binds __svcThreadGetId to svcRtxThreadGetId |
| `trap osThreadGetName svcRtxThreadGetName` | `osThreadGetName` → `svcRtxThreadGetName` | yes | osThreadGetName traps through __svcThreadGetName at Source/rtx_thread.c:2454; Source/rtx_thread.c:2327 binds __svcThreadGetName to svcRtxThreadGetName |
| `trap osThreadGetPriority svcRtxThreadGetPriority` | `osThreadGetPriority` → `svcRtxThreadGetPriority` | yes | osThreadGetPriority traps through __svcThreadGetPriority at Source/rtx_thread.c:2556; Source/rtx_thread.c:2335 binds __svcThreadGetPriority to svcRtxThreadGetPriority |
| `trap osThreadGetStackSize svcRtxThreadGetStackSize` | `osThreadGetStackSize` → `svcRtxThreadGetStackSize` | yes | osThreadGetStackSize traps through __svcThreadGetStackSize at Source/rtx_thread.c:2516; Source/rtx_thread.c:2332 binds __svcThreadGetStackSize to svcRtxThreadGetStackSize |
| `trap osThreadGetStackSpace svcRtxThreadGetStackSpace` | `osThreadGetStackSpace` → `svcRtxThreadGetStackSpace` | yes | osThreadGetStackSpace traps through __svcThreadGetStackSpace at Source/rtx_thread.c:2529; Source/rtx_thread.c:2333 binds __svcThreadGetStackSpace to svcRtxThreadGetStackSpace |
| `trap osThreadGetState svcRtxThreadGetState` | `osThreadGetState` → `svcRtxThreadGetState` | yes | osThreadGetState traps through __svcThreadGetState at Source/rtx_thread.c:2503; Source/rtx_thread.c:2331 binds __svcThreadGetState to svcRtxThreadGetState |
| `trap osThreadGetZone svcRtxThreadGetZone` | `osThreadGetZone` → `svcRtxThreadGetZone` | yes | osThreadGetZone traps through __svcThreadGetZone at Source/rtx_thread.c:2478; Source/rtx_thread.c:2329 binds __svcThreadGetZone to svcRtxThreadGetZone |
| `trap osThreadJoin svcRtxThreadJoin` | `osThreadJoin` → `svcRtxThreadJoin` | yes | osThreadJoin traps through __svcThreadJoin at Source/rtx_thread.c:2626; Source/rtx_thread.c:2340 binds __svcThreadJoin to svcRtxThreadJoin |
| `trap osThreadNew svcRtxThreadNew` | `osThreadNew` → `svcRtxThreadNew` | yes | osThreadNew traps through __svcThreadNew at Source/rtx_thread.c:2442; Source/rtx_thread.c:2326 binds __svcThreadNew to svcRtxThreadNew |
| `trap osThreadProtectPrivileged svcRtxThreadProtectPrivileged` | `osThreadProtectPrivileged` → `svcRtxThreadProtectPrivileged` | yes | osThreadProtectPrivileged traps through __svcThreadProtectPrivileged at Source/rtx_thread.c:2676; Source/rtx_thread.c:2344 binds __svcThreadProtectPrivileged to svcRtxThreadProtectPrivileged |
| `trap osThreadResume svcRtxThreadResume` | `osThreadResume` → `svcRtxThreadResume` | yes | osThreadResume traps through __svcThreadResume at Source/rtx_thread.c:2598; Source/rtx_thread.c:2338 binds __svcThreadResume to svcRtxThreadResume |
| `trap osThreadResumeClass svcRtxThreadResumeClass` | `osThreadResumeClass` → `svcRtxThreadResumeClass` | yes | osThreadResumeClass traps through __svcThreadResumeClass at Source/rtx_thread.c:2712; Source/rtx_thread.c:2346 binds __svcThreadResumeClass to svcRtxThreadResumeClass |
| `trap osThreadSetAffinityMask svcRtxThreadSetAffinityMask` | `osThreadSetAffinityMask` → `svcRtxThreadSetAffinityMask` | yes | osThreadSetAffinityMask traps through __svcThreadSetAffinityMask at Source/rtx_thread.c:2743; Source/rtx_thread.c:2347 binds __svcThreadSetAffinityMask to svcRtxThreadSetAffinityMask |
| `trap osThreadSetPriority svcRtxThreadSetPriority` | `osThreadSetPriority` → `svcRtxThreadSetPriority` | yes | osThreadSetPriority traps through __svcThreadSetPriority at Source/rtx_thread.c:2543; Source/rtx_thread.c:2334 binds __svcThreadSetPriority to svcRtxThreadSetPriority |
| `trap osThreadSuspend svcRtxThreadSuspend` | `osThreadSuspend` → `svcRtxThreadSuspend` | yes | osThreadSuspend traps through __svcThreadSuspend at Source/rtx_thread.c:2584; Source/rtx_thread.c:2337 binds __svcThreadSuspend to svcRtxThreadSuspend |
| `trap osThreadSuspendClass svcRtxThreadSuspendClass` | `osThreadSuspendClass` → `svcRtxThreadSuspendClass` | yes | osThreadSuspendClass traps through __svcThreadSuspendClass at Source/rtx_thread.c:2694; Source/rtx_thread.c:2345 binds __svcThreadSuspendClass to svcRtxThreadSuspendClass |
| `trap osThreadTerminate svcRtxThreadTerminate` | `osThreadTerminate` → `svcRtxThreadTerminate` | yes | osThreadTerminate traps through __svcThreadTerminate at Source/rtx_thread.c:2648; Source/rtx_thread.c:2342 binds __svcThreadTerminate to svcRtxThreadTerminate |
| `trap osThreadYield svcRtxThreadYield` | `osThreadYield` → `svcRtxThreadYield` | yes | osThreadYield traps through __svcThreadYield at Source/rtx_thread.c:2570; Source/rtx_thread.c:2336 binds __svcThreadYield to svcRtxThreadYield |
| `trap osTimerDelete svcRtxTimerDelete` | `osTimerDelete` → `svcRtxTimerDelete` | yes | osTimerDelete traps through __svcTimerDelete at Source/rtx_timer.c:630; Source/rtx_timer.c:548 binds __svcTimerDelete to svcRtxTimerDelete |
| `trap osTimerGetName svcRtxTimerGetName` | `osTimerGetName` → `svcRtxTimerGetName` | yes | osTimerGetName traps through __svcTimerGetName at Source/rtx_timer.c:575; Source/rtx_timer.c:544 binds __svcTimerGetName to svcRtxTimerGetName |
| `trap osTimerIsRunning svcRtxTimerIsRunning` | `osTimerIsRunning` → `svcRtxTimerIsRunning` | yes | osTimerIsRunning traps through __svcTimerIsRunning at Source/rtx_timer.c:616; Source/rtx_timer.c:547 binds __svcTimerIsRunning to svcRtxTimerIsRunning |
| `trap osTimerNew svcRtxTimerNew` | `osTimerNew` → `svcRtxTimerNew` | yes | osTimerNew traps through __svcTimerNew at Source/rtx_timer.c:563; Source/rtx_timer.c:543 binds __svcTimerNew to svcRtxTimerNew |
| `trap osTimerStart svcRtxTimerStart` | `osTimerStart` → `svcRtxTimerStart` | yes | osTimerStart traps through __svcTimerStart at Source/rtx_timer.c:589; Source/rtx_timer.c:545 binds __svcTimerStart to svcRtxTimerStart |
| `trap osTimerStop svcRtxTimerStop` | `osTimerStop` → `svcRtxTimerStop` | yes | osTimerStop traps through __svcTimerStop at Source/rtx_timer.c:603; Source/rtx_timer.c:546 binds __svcTimerStop to svcRtxTimerStop |
| `call os% isrRtx%` | `osEventFlagsSet` → `isrRtxEventFlagsSet` | yes | osEventFlagsSet calls isrRtxEventFlagsSet at Source/rtx_evflags.c:680 |
| `call os% isrRtx%` | `osEventFlagsWait` → `isrRtxEventFlagsWait` | yes | osEventFlagsWait calls isrRtxEventFlagsWait at Source/rtx_evflags.c:718 |
| `call os% isrRtx%` | `osMemoryPoolAlloc` → `isrRtxMemoryPoolAlloc` | yes | osMemoryPoolAlloc calls isrRtxMemoryPoolAlloc at Source/rtx_mempool.c:769 |
| `call os% isrRtx%` | `osMemoryPoolFree` → `isrRtxMemoryPoolFree` | yes | osMemoryPoolFree calls isrRtxMemoryPoolFree at Source/rtx_mempool.c:782 |
| `call os% isrRtx%` | `osMessageQueueGet` → `isrRtxMessageQueueGet` | yes | osMessageQueueGet calls isrRtxMessageQueueGet at Source/rtx_msgqueue.c:1022 |
| `call os% isrRtx%` | `osMessageQueuePut` → `isrRtxMessageQueuePut` | yes | osMessageQueuePut calls isrRtxMessageQueuePut at Source/rtx_msgqueue.c:1009 |
| `call os% isrRtx%` | `osSemaphoreAcquire` → `isrRtxSemaphoreAcquire` | yes | osSemaphoreAcquire calls isrRtxSemaphoreAcquire at Source/rtx_semaphore.c:606 |
| `call os% isrRtx%` | `osSemaphoreRelease` → `isrRtxSemaphoreRelease` | yes | osSemaphoreRelease calls isrRtxSemaphoreRelease at Source/rtx_semaphore.c:619 |
| `call os% isrRtx%` | `osThreadFlagsSet` → `isrRtxThreadFlagsSet` | yes | osThreadFlagsSet calls isrRtxThreadFlagsSet at Source/rtx_thread.c:2792 |
| `call svcRtxThreadFlagsWait ThreadFlagsCheck` | `svcRtxThreadFlagsWait` → `ThreadFlagsCheck` | no | svcRtxThreadFlagsWait calls `ThreadFlagsCheck(thread, flags, options)` at Source/rtx_thread.c:2301: the running thread is inserted before flags |
| `call svcRtxEventFlagsWait EventFlagsCheck` | `svcRtxEventFlagsWait` → `EventFlagsCheck` | yes | svcRtxEventFlagsWait calls `EventFlagsCheck(ef, flags, options)` at Source/rtx_evflags.c:513, where ef is ef_id cast by osRtxEventFlagsId (the same word) |
| `call svcRtxThreadFeedWatchdog osRtxThreadWatchdogInsert` | `svcRtxThreadFeedWatchdog` → `osRtxThreadWatchdogInsert` | no | svcRtxThreadFeedWatchdog calls `osRtxThreadWatchdogInsert(thread, ticks)` at Source/rtx_thread.c:1759: the running thread is inserted before ticks |

## chibios

| TYPE | bytes | condition | evidence |
| --- | --- | --- | --- |
| `sysinterval_t` | 4 | CH_CFG_INTERVALS_SIZE=32 (template chconf.h); 2 bytes when 16, 8 bytes when 64 | os/rt/include/chtime.h:118-124; os/rt/templates/chconf.h:83; vehicle src/cfg/chconf.h:93 |
| `systime_t` | 4 | CH_CFG_ST_RESOLUTION=32 (template chconf.h); 2 bytes when 16, 8 bytes when 64 | os/rt/include/chtime.h:106-112; os/rt/templates/chconf.h:66; vehicle src/cfg/chconf.h:76 |

| API symbol | parameters | definition | DWARF cross-check |
| --- | --- | --- | --- |
| `chThdYield` (scheduler) | `(none)` | os/rt/src/chthreads.c:722 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSleep` (scheduler) | `time:sysinterval_t` | os/rt/src/chthreads.c:657 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSetPriority` (scheduler) | `newprio:w` | os/rt/src/chthreads.c:602 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSleepUntil` (scheduler) | `time:systime_t` | os/rt/src/chthreads.c:677 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSleepUntilWindowed` (scheduler) | `prev:systime_t next:systime_t` | os/rt/src/chthreads.c:702 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchRescheduleS` (scheduler) | `(none)` | os/rt/src/chschd.c:458 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchGoSleepS` (scheduler) | `newstate:w` | os/rt/src/chschd.c:305 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchGoSleepTimeoutS` (scheduler) | `newstate:w timeout:sysinterval_t` | os/rt/src/chschd.c:359 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchWakeupS` (scheduler) | `ntp:p msg:w` | os/rt/src/chschd.c:397 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchReadyI` (scheduler) | `tp:p` | os/rt/src/chschd.c:280 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSchDoYieldS` (scheduler) | `(none)` | os/rt/src/chschd.c:602 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSleepS` (scheduler) | `ticks:sysinterval_t` | os/rt/include/chthreads.h:447 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreate` (thread) | `tdp:p` | os/rt/src/chthreads.c:288 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreateI` (thread) | `tdp:p` | os/rt/src/chthreads.c:267 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreateSuspended` (thread) | `tdp:p` | os/rt/src/chthreads.c:226 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreateSuspendedI` (thread) | `tdp:p` | os/rt/src/chthreads.c:171 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdStart` (thread) | `tp:p` | os/rt/src/chthreads.c:383 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdExit` (thread) | `msg:w` | os/rt/src/chthreads.c:481 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdExitS` (thread) | `msg:w` | os/rt/src/chthreads.c:505 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdWait` (thread) | `tp:p` | os/rt/src/chthreads.c:562 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdTerminate` (thread) | `tp:p` | os/rt/src/chthreads.c:638 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdAddRef` (thread) | `tp:p` | os/rt/src/chthreads.c:405 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdRelease` (thread) | `tp:p` | os/rt/src/chthreads.c:431 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSuspendS` (thread) | `trp:p` | os/rt/src/chthreads.c:739 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdSuspendTimeoutS` (thread) | `trp:p timeout:sysinterval_t` | os/rt/src/chthreads.c:770 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdResumeI` (thread) | `trp:p msg:w` | os/rt/src/chthreads.c:795 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdResumeS` (thread) | `trp:p msg:w` | os/rt/src/chthreads.c:818 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdResume` (thread) | `trp:p msg:w` | os/rt/src/chthreads.c:840 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdEnqueueTimeoutS` (thread) | `tqp:p timeout:sysinterval_t` | os/rt/src/chthreads.c:870 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdDequeueNextI` (thread) | `tqp:p msg:w` | os/rt/src/chthreads.c:891 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdDequeueAllI` (thread) | `tqp:p msg:w` | os/rt/src/chthreads.c:906 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdStartI` (thread) | `tp:p` | os/rt/include/chthreads.h:428 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdGetPriorityX` (thread) | `(none)` | os/rt/include/chthreads.h:354 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdGetSelfX` (thread) | `(none)` | os/rt/include/chthreads.h:341 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdGetWorkingAreaX` (thread) | `tp:p` | os/rt/include/chthreads.h:386 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdTerminatedX` (thread) | `tp:p` | os/rt/include/chthreads.h:401 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdShouldTerminateX` (thread) | `(none)` | os/rt/include/chthreads.h:414 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdQueueObjectInit` (thread) | `tqp:p` | os/rt/include/chthreads.h:461 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdQueueIsEmptyI` (thread) | `tqp:p` | os/rt/include/chthreads.h:476 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemWait` (semaphore) | `sp:p` | os/rt/src/chsem.c:169 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemWaitTimeout` (semaphore) | `sp:p timeout:sysinterval_t` | os/rt/src/chsem.c:230 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemWaitTimeoutS` (semaphore) | `sp:p timeout:sysinterval_t` | os/rt/src/chsem.c:259 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemSignal` (semaphore) | `sp:p` | os/rt/src/chsem.c:290 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemSignalI` (semaphore) | `sp:p` | os/rt/src/chsem.c:315 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemWaitS` (semaphore) | `sp:p` | os/rt/src/chsem.c:191 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemSignalWait` (semaphore) | `sps:p spw:p` | os/rt/src/chsem.c:374 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemResetWithMessage` (semaphore) | `sp:p n:w msg:w` | os/rt/src/chsem.c:118 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemResetWithMessageI` (semaphore) | `sp:p n:w msg:w` | os/rt/src/chsem.c:143 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemAddCounterI` (semaphore) | `sp:p n:w` | os/rt/src/chsem.c:345 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemObjectInit` (semaphore) | `sp:p n:w` | os/rt/src/chsem.c:97 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemReset` (semaphore) | `sp:p n:w` | os/rt/include/chsem.h:123 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemResetI` (semaphore) | `sp:p n:w` | os/rt/include/chsem.h:145 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemFastWaitI` (semaphore) | `sp:p` | os/rt/include/chsem.h:158 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemFastSignalI` (semaphore) | `sp:p` | os/rt/include/chsem.h:174 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSemGetCounterI` (semaphore) | `sp:p` | os/rt/include/chsem.h:189 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemObjectInit` (semaphore) | `bsp:p taken:w` | os/oslib/include/chbsem.h:124 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemWait` (semaphore) | `bsp:p` | os/oslib/include/chbsem.h:141 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemWaitS` (semaphore) | `bsp:p` | os/oslib/include/chbsem.h:158 | chibios-vehicle-O0, chibios-vehicle-O2 |
| `chBSemWaitTimeout` (semaphore) | `bsp:p timeout:sysinterval_t` | os/oslib/include/chbsem.h:211 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemWaitTimeoutS` (semaphore) | `bsp:p timeout:sysinterval_t` | os/oslib/include/chbsem.h:184 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemSignal` (semaphore) | `bsp:p` | os/oslib/include/chbsem.h:282 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemSignalI` (semaphore) | `bsp:p` | os/oslib/include/chbsem.h:266 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemReset` (semaphore) | `bsp:p taken:w` | os/oslib/include/chbsem.h:253 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemResetI` (semaphore) | `bsp:p taken:w` | os/oslib/include/chbsem.h:232 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chBSemGetStateI` (semaphore) | `bsp:p` | os/oslib/include/chbsem.h:300 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxLock` (mutex) | `mp:p` | os/rt/src/chmtx.c:123 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxTryLock` (mutex) | `mp:p` | os/rt/src/chmtx.c:257 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxUnlock` (mutex) | `mp:p` | os/rt/src/chmtx.c:326 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxUnlockAll` (mutex) | `(none)` | os/rt/src/chmtx.c:531 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxLockS` (mutex) | `mp:p` | os/rt/src/chmtx.c:139 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxTryLockS` (mutex) | `mp:p` | os/rt/src/chmtx.c:284 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxUnlockS` (mutex) | `mp:p` | os/rt/src/chmtx.c:413 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxUnlockAllS` (mutex) | `(none)` | os/rt/src/chmtx.c:490 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxObjectInit` (mutex) | `mp:p` | os/rt/src/chmtx.c:103 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxGetOwnerI` (mutex) | `mp:p` | os/rt/include/chmtx.h:144 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxGetNextMutexX` (mutex) | `(none)` | os/rt/include/chmtx.h:159 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMtxQueueNotEmptyS` (mutex) | `mp:p` | os/rt/include/chmtx.h:128 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondSignal` (condvar) | `cp:p` | os/rt/src/chcond.c:89 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondSignalI` (condvar) | `cp:p` | os/rt/src/chcond.c:111 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondBroadcast` (condvar) | `cp:p` | os/rt/src/chcond.c:130 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondBroadcastI` (condvar) | `cp:p` | os/rt/src/chcond.c:149 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondWait` (condvar) | `cp:p` | os/rt/src/chcond.c:179 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondWaitS` (condvar) | `cp:p` | os/rt/src/chcond.c:205 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondWaitTimeout` (condvar) | `cp:p timeout:sysinterval_t` | os/rt/src/chcond.c:257 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondWaitTimeoutS` (condvar) | `cp:p timeout:sysinterval_t` | os/rt/src/chcond.c:295 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCondObjectInit` (condvar) | `cp:p` | os/rt/src/chcond.c:75 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtSignal` (event) | `tp:p events:w` | os/rt/src/chevents.c:319 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtSignalI` (event) | `tp:p events:w` | os/rt/src/chevents.c:295 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitOneTimeout` (event) | `events:w timeout:sysinterval_t` | os/rt/src/chevents.c:528 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitAnyTimeout` (event) | `events:w timeout:sysinterval_t` | os/rt/src/chevents.c:571 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitAllTimeout` (event) | `events:w timeout:sysinterval_t` | os/rt/src/chevents.c:612 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitOne` (event) | `events:w` | os/rt/src/chevents.c:432 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitAny` (event) | `events:w` | os/rt/src/chevents.c:462 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtWaitAll` (event) | `events:w` | os/rt/src/chevents.c:490 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtBroadcastFlags` (event) | `esp:p flags:w` | os/rt/src/chevents.c:380 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtBroadcastFlagsI` (event) | `esp:p flags:w` | os/rt/src/chevents.c:346 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtRegisterMaskWithFlags` (event) | `esp:p elp:p events:w wflags:w` | os/rt/src/chevents.c:135 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtRegisterMaskWithFlagsI` (event) | `esp:p elp:p events:w wflags:w` | os/rt/src/chevents.c:103 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtUnregister` (event) | `esp:p elp:p` | os/rt/src/chevents.c:158 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtGetAndClearEvents` (event) | `events:w` | os/rt/src/chevents.c:207 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtGetAndClearEventsI` (event) | `events:w` | os/rt/src/chevents.c:187 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtAddEvents` (event) | `events:w` | os/rt/src/chevents.c:226 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtGetAndClearFlags` (event) | `elp:p` | os/rt/src/chevents.c:270 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtGetAndClearFlagsI` (event) | `elp:p` | os/rt/src/chevents.c:247 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtObjectInit` (event) | `esp:p` | os/rt/include/chevents.h:175 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtRegister` (event) | `esp:p elp:p event:w` | os/rt/include/chevents.h:214 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtRegisterMask` (event) | `esp:p elp:p events:w` | os/rt/include/chevents.h:194 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtBroadcast` (event) | `esp:p` | os/rt/include/chevents.h:242 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtBroadcastI` (event) | `esp:p` | os/rt/include/chevents.h:259 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtAddEventsI` (event) | `events:w` | os/rt/include/chevents.h:273 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtGetEventsX` (event) | `(none)` | os/rt/include/chevents.h:286 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chEvtIsListeningI` (event) | `esp:p` | os/rt/include/chevents.h:229 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostTimeout` (queue) | `mbp:p msg:w timeout:sysinterval_t` | os/oslib/src/chmboxes.c:165 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostTimeoutS` (queue) | `mbp:p msg:w timeout:sysinterval_t` | os/oslib/src/chmboxes.c:194 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostAheadTimeout` (queue) | `mbp:p msg:w timeout:sysinterval_t` | os/oslib/src/chmboxes.c:290 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostAheadTimeoutS` (queue) | `mbp:p msg:w timeout:sysinterval_t` | os/oslib/src/chmboxes.c:319 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBFetchTimeout` (queue) | `mbp:p msgp:p timeout:sysinterval_t` | os/oslib/src/chmboxes.c:415 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBFetchTimeoutS` (queue) | `mbp:p msgp:p timeout:sysinterval_t` | os/oslib/src/chmboxes.c:444 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostI` (queue) | `mbp:p msg:w` | os/oslib/src/chmboxes.c:243 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPostAheadI` (queue) | `mbp:p msg:w` | os/oslib/src/chmboxes.c:368 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBFetchI` (queue) | `mbp:p msgp:p` | os/oslib/src/chmboxes.c:493 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBReset` (queue) | `mbp:p` | os/oslib/src/chmboxes.c:113 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBResetI` (queue) | `mbp:p` | os/oslib/src/chmboxes.c:133 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBObjectInit` (queue) | `mbp:p buf:p n:w` | os/oslib/src/chmboxes.c:87 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeWriteTimeout` (queue) | `pp:p bp:p n:w timeout:sysinterval_t` | os/oslib/src/chpipes.c:278 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeReadTimeout` (queue) | `pp:p bp:p n:w timeout:sysinterval_t` | os/oslib/src/chpipes.c:343 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeReset` (queue) | `pp:p` | os/oslib/src/chpipes.c:236 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeObjectInit` (queue) | `pp:p buf:p n:w` | os/oslib/src/chpipes.c:207 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBPeekI` (queue) | `mbp:p` | os/oslib/include/chmboxes.h:186 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBGetUsedCountI` (queue) | `mbp:p` | os/oslib/include/chmboxes.h:152 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBGetFreeCountI` (queue) | `mbp:p` | os/oslib/include/chmboxes.h:167 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBGetSizeI` (queue) | `mbp:p` | os/oslib/include/chmboxes.h:136 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMBResumeX` (queue) | `mbp:p` | os/oslib/include/chmboxes.h:200 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoObjectInit` (queue) | `ofp:p objsize:w objn:w objbuf:p msgbuf:p` | os/oslib/include/chobjfifos.h:154 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoObjectInitAligned` (queue) | `ofp:p objsize:w objn:w objalign:w objbuf:p msgbuf:p` | os/oslib/include/chobjfifos.h:128 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoTakeObjectTimeout` (queue) | `ofp:p timeout:sysinterval_t` | os/oslib/include/chobjfifos.h:213 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoTakeObjectTimeoutS` (queue) | `ofp:p timeout:sysinterval_t` | os/oslib/include/chobjfifos.h:192 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoTakeObjectI` (queue) | `ofp:p` | os/oslib/include/chobjfifos.h:172 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObject` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:304 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObjectS` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:287 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObjectI` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:270 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObjectAhead` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:355 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObjectAheadS` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:338 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoSendObjectAheadI` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:321 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReceiveObjectTimeout` (queue) | `ofp:p objpp:p timeout:sysinterval_t` | os/oslib/include/chobjfifos.h:419 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReceiveObjectTimeoutS` (queue) | `ofp:p objpp:p timeout:sysinterval_t` | os/oslib/include/chobjfifos.h:396 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReceiveObjectI` (queue) | `ofp:p objpp:p` | os/oslib/include/chobjfifos.h:374 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReturnObject` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:255 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReturnObjectS` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:241 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFifoReturnObjectI` (queue) | `ofp:p objp:p` | os/oslib/include/chobjfifos.h:227 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeResume` (queue) | `pp:p` | os/oslib/include/chpipes.h:199 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeGetSize` (queue) | `pp:p` | os/oslib/include/chpipes.h:158 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeGetUsedCount` (queue) | `pp:p` | os/oslib/include/chpipes.h:174 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPipeGetFreeCount` (queue) | `pp:p` | os/oslib/include/chpipes.h:187 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobObjectInit` (queue) | `jqp:p jobsn:w jobsbuf:p msgbuf:p` | os/oslib/include/chjobs.h:139 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobGet` (queue) | `jqp:p` | os/oslib/include/chjobs.h:159 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobGetI` (queue) | `jqp:p` | os/oslib/include/chjobs.h:173 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobGetTimeout` (queue) | `jqp:p timeout:sysinterval_t` | os/oslib/include/chjobs.h:214 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobGetTimeoutS` (queue) | `jqp:p timeout:sysinterval_t` | os/oslib/include/chjobs.h:193 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPost` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:261 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPostI` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:229 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPostS` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:245 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPostAhead` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:309 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPostAheadI` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:277 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chJobPostAheadS` (queue) | `jqp:p jp:p` | os/oslib/include/chjobs.h:293 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgSend` (message) | `tp:p msg:w` | os/rt/src/chmsg.c:81 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgWaitS` (message) | `(none)` | os/rt/src/chmsg.c:115 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgWaitTimeoutS` (message) | `timeout:sysinterval_t` | os/rt/src/chmsg.c:152 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgPollS` (message) | `(none)` | os/rt/src/chmsg.c:186 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgRelease` (message) | `tp:p msg:w` | os/rt/src/chmsg.c:208 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgWait` (message) | `(none)` | os/rt/include/chmsg.h:95 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgWaitTimeout` (message) | `timeout:sysinterval_t` | os/rt/include/chmsg.h:128 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgPoll` (message) | `(none)` | os/rt/include/chmsg.h:155 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgGet` (message) | `tp:p` | os/rt/include/chmsg.h:190 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgReleaseS` (message) | `tp:p msg:w` | os/rt/include/chmsg.h:207 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chMsgIsPendingI` (message) | `tp:p` | os/rt/include/chmsg.h:173 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTDoSetI` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/src/chvt.c:277 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTDoResetI` (timer) | `vtp:p` | os/rt/src/chvt.c:338 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTDoSetContinuousI` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/src/chvt.c:314 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetRemainingIntervalI` (timer) | `vtp:p` | os/rt/src/chvt.c:424 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetTimeStampI` (timer) | `(none)` | os/rt/src/chvt.c:626 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTResetTimeStampI` (timer) | `(none)` | os/rt/src/chvt.c:657 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTDoTickI` (timer) | `(none)` | os/rt/src/chvt.c:464 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetTimeStamp` (timer) | `(none)` | os/rt/include/chvt.h:474 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTResetTimeStamp` (timer) | `(none)` | os/rt/include/chvt.h:491 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTObjectInit` (timer) | `vtp:p` | os/rt/include/chvt.h:104 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTSet` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/include/chvt.h:360 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTSetI` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/include/chvt.h:331 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTSetContinuous` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/include/chvt.h:419 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTSetContinuousI` (timer) | `vtp:p delay:sysinterval_t vtfunc:p par:p` | os/rt/include/chvt.h:390 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTReset` (timer) | `vtp:p` | os/rt/include/chvt.h:302 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTResetI` (timer) | `vtp:p` | os/rt/include/chvt.h:285 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTIsArmed` (timer) | `vtp:p` | os/rt/include/chvt.h:265 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTIsArmedI` (timer) | `vtp:p` | os/rt/include/chvt.h:248 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetReloadIntervalX` (timer) | `vtp:p` | os/rt/include/chvt.h:435 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTSetReloadIntervalX` (timer) | `vtp:p reload:sysinterval_t` | os/rt/include/chvt.h:452 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetSystemTime` (timer) | `(none)` | os/rt/include/chvt.h:141 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTGetSystemTimeX` (timer) | `(none)` | os/rt/include/chvt.h:122 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTIsSystemTimeWithin` (timer) | `start:systime_t end:systime_t` | os/rt/include/chvt.h:195 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTIsSystemTimeWithinX` (timer) | `start:systime_t end:systime_t` | os/rt/include/chvt.h:177 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chVTTimeElapsedSinceX` (timer) | `start:systime_t` | os/rt/include/chvt.h:159 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolAlloc` (memory) | `mp:p` | os/oslib/src/chmempools.c:161 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolAllocI` (memory) | `mp:p` | os/oslib/src/chmempools.c:129 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolFree` (memory) | `mp:p objp:p` | os/oslib/src/chmempools.c:207 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolFreeI` (memory) | `mp:p objp:p` | os/oslib/src/chmempools.c:183 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAllocTimeout` (memory) | `gmp:p timeout:sysinterval_t` | os/oslib/src/chmempools.c:302 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAllocTimeoutS` (memory) | `gmp:p timeout:sysinterval_t` | os/oslib/src/chmempools.c:275 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolFree` (memory) | `gmp:p objp:p` | os/oslib/src/chmempools.c:325 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolObjectInitAligned` (memory) | `mp:p size:w align:w provider:p` | os/oslib/src/chmempools.c:77 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolLoadArray` (memory) | `mp:p p:p n:w` | os/oslib/src/chmempools.c:106 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolObjectInitAligned` (memory) | `gmp:p size:w align:w` | os/oslib/src/chmempools.c:226 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolLoadArray` (memory) | `gmp:p p:p n:w` | os/oslib/src/chmempools.c:247 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapAllocAligned` (memory) | `heapp:p size:w align:w` | os/oslib/src/chmemheaps.c:172 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapFree` (memory) | `p:p` | os/oslib/src/chmemheaps.c:293 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapStatus` (memory) | `heapp:p totalp:p largestp:p` | os/oslib/src/chmemheaps.c:357 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapObjectInit` (memory) | `heapp:p buf:p size:w` | os/oslib/src/chmemheaps.c:131 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocFromBase` (memory) | `size:w align:w offset:w` | os/oslib/src/chmemcore.c:178 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocFromTop` (memory) | `size:w align:w offset:w` | os/oslib/src/chmemcore.c:202 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocFromBaseI` (memory) | `size:w align:w offset:w` | os/oslib/src/chmemcore.c:112 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocFromTopI` (memory) | `size:w align:w offset:w` | os/oslib/src/chmemcore.c:145 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreGetStatusX` (memory) | `(none)` | os/oslib/src/chmemcore.c:219 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAlloc` (memory) | `size:w` | os/oslib/include/chmemcore.h:202 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocI` (memory) | `size:w` | os/oslib/include/chmemcore.h:185 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocAligned` (memory) | `size:w align:w` | os/oslib/include/chmemcore.h:168 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCoreAllocAlignedI` (memory) | `size:w align:w` | os/oslib/include/chmemcore.h:150 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapAlloc` (memory) | `heapp:p size:w` | os/oslib/include/chmemheaps.h:154 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chHeapGetSize` (memory) | `p:p` | os/oslib/include/chmemheaps.h:169 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolObjectInit` (memory) | `mp:p size:w provider:p` | os/oslib/include/chmempools.h:189 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolAdd` (memory) | `mp:p objp:p` | os/oslib/include/chmempools.h:210 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chPoolAddI` (memory) | `mp:p objp:p` | os/oslib/include/chmempools.h:229 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolObjectInit` (memory) | `gmp:p size:w` | os/oslib/include/chmempools.h:245 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAllocI` (memory) | `gmp:p` | os/oslib/include/chmempools.h:275 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolFreeI` (memory) | `gmp:p objp:p` | os/oslib/include/chmempools.h:299 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolFreeS` (memory) | `gmp:p objp:p` | os/oslib/include/chmempools.h:317 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAdd` (memory) | `gmp:p objp:p` | os/oslib/include/chmempools.h:337 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAddI` (memory) | `gmp:p objp:p` | os/oslib/include/chmempools.h:356 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolAddS` (memory) | `gmp:p objp:p` | os/oslib/include/chmempools.h:375 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chGuardedPoolGetCounterI` (memory) | `gmp:p` | os/oslib/include/chmempools.h:260 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysInit` (system) | `(none)` | os/rt/src/chsys.c:159 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysHalt` (system) | `reason:p` | os/rt/src/chsys.c:209 | chibios-vehicle-O0, chibios-vehicle-O2 |
| `chSysGetStatusAndLockX` (system) | `(none)` | os/rt/src/chsys.c:420 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysRestoreStatusX` (system) | `sts:w` | os/rt/src/chsys.c:443 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysPolledDelayX` (system) | `cycles:w` | os/rt/src/chsys.c:492 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysIsCounterWithinX` (system) | `cnt:w start:w end:w` | os/rt/src/chsys.c:475 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysIntegrityCheckI` (system) | `testmask:w` | os/rt/src/chsys.c:280 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysWaitSystemState` (system) | `state:w` | os/rt/src/chsys.c:142 | chibios-vehicle-O0, chibios-vehicle-O2 |
| `chSysGetIdleThreadX` (system) | `(none)` | os/rt/src/chsys.c:248 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysTimerHandlerI` (system) | `(none)` | os/rt/src/chsys.c:386 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chInstanceObjectInit` (system) | `oip:p oicp:p` | os/rt/src/chinstances.c:89 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysLock` (system) | `(none)` | os/rt/include/chsys.h:407 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysUnlock` (system) | `(none)` | os/rt/include/chsys.h:421 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysLockFromISR` (system) | `(none)` | os/rt/include/chsys.h:451 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysUnlockFromISR` (system) | `(none)` | os/rt/include/chsys.h:473 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysUnconditionalLock` (system) | `(none)` | os/rt/include/chsys.h:487 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysUnconditionalUnlock` (system) | `(none)` | os/rt/include/chsys.h:501 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysDisable` (system) | `(none)` | os/rt/include/chsys.h:362 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysEnable` (system) | `(none)` | os/rt/include/chsys.h:394 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chSysSuspend` (system) | `(none)` | os/rt/include/chsys.h:379 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegFirstThread` (registry) | `(none)` | os/rt/src/chregistry.c:159 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegNextThread` (registry) | `tp:p` | os/rt/src/chregistry.c:187 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegFindThreadByName` (registry) | `name:p` | os/rt/src/chregistry.c:230 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegFindThreadByPointer` (registry) | `tp:p` | os/rt/src/chregistry.c:257 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegFindThreadByWorkingArea` (registry) | `wa:p` | os/rt/src/chregistry.c:286 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegSetThreadName` (registry) | `name:p` | os/rt/include/chregistry.h:165 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegSetThreadNameX` (registry) | `tp:p name:p` | os/rt/include/chregistry.h:205 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRegGetThreadNameX` (registry) | `tp:p` | os/rt/include/chregistry.h:185 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chDelegateCallDirect0` (delegate) | `tp:p func:p` | os/oslib/include/chdelegates.h:124 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chDelegateCallDirect1` (delegate) | `tp:p func:p p1:w` | os/oslib/include/chdelegates.h:140 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chDelegateCallDirect2` (delegate) | `tp:p func:p p1:w p2:w` | os/oslib/include/chdelegates.h:158 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chDelegateCallDirect3` (delegate) | `tp:p func:p p1:w p2:w p3:w` | os/oslib/include/chdelegates.h:177 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chDelegateCallDirect4` (delegate) | `tp:p func:p p1:w p2:w p3:w p4:w` | os/oslib/include/chdelegates.h:197 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCacheObjectInit` (cache) | `ocp:p hashn:w hashp:p objn:w objsz:w objvp:p readf:p writef:p` | os/oslib/src/chobjcaches.c:240 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCacheReleaseObjectI` (cache) | `ocp:p objp:p` | os/oslib/src/chobjcaches.c:378 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chCacheReleaseObject` (cache) | `ocp:p objp:p` | os/oslib/include/chobjcaches.h:295 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryRegisterObject` (factory) | `name:p objp:p` | os/oslib/src/chfactory.c:300 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindObject` (factory) | `name:p` | os/oslib/src/chfactory.c:332 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindObjectByPointer` (factory) | `objp:p` | os/oslib/src/chfactory.c:357 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleaseObject` (factory) | `rop:p` | os/oslib/src/chfactory.c:390 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryCreateBuffer` (factory) | `name:p size:w` | os/oslib/src/chfactory.c:418 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindBuffer` (factory) | `name:p` | os/oslib/src/chfactory.c:450 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleaseBuffer` (factory) | `dbp:p` | os/oslib/src/chfactory.c:472 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryCreateSemaphore` (factory) | `name:p n:w` | os/oslib/src/chfactory.c:498 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindSemaphore` (factory) | `name:p` | os/oslib/src/chfactory.c:529 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleaseSemaphore` (factory) | `dsp:p` | os/oslib/src/chfactory.c:551 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryCreateMailbox` (factory) | `name:p n:w` | os/oslib/src/chfactory.c:579 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindMailbox` (factory) | `name:p` | os/oslib/src/chfactory.c:612 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleaseMailbox` (factory) | `dmp:p` | os/oslib/src/chfactory.c:634 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryCreateObjectsFIFO` (factory) | `name:p objsize:w objn:w objalign:w` | os/oslib/src/chfactory.c:664 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindObjectsFIFO` (factory) | `name:p` | os/oslib/src/chfactory.c:712 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleaseObjectsFIFO` (factory) | `dofp:p` | os/oslib/src/chfactory.c:734 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryCreatePipe` (factory) | `name:p size:w` | os/oslib/src/chfactory.c:762 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryFindPipe` (factory) | `name:p` | os/oslib/src/chfactory.c:795 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryReleasePipe` (factory) | `dpp:p` | os/oslib/src/chfactory.c:817 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryDuplicateReference` (factory) | `dep:p` | os/oslib/include/chfactory.h:409 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryGetObject` (factory) | `rop:p` | os/oslib/include/chfactory.h:425 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chFactoryGetBufferSize` (factory) | `dbp:p` | os/oslib/include/chfactory.h:440 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chTMObjectInit` (measurement) | `tmp:p` | os/rt/src/chtm.c:79 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chTMStartMeasurementX` (measurement) | `tmp:p` | os/rt/src/chtm.c:96 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chTMStopMeasurementX` (measurement) | `tmp:p` | os/rt/src/chtm.c:109 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chTMChainMeasurementToX` (measurement) | `tmp1:p tmp2:p` | os/rt/src/chtm.c:126 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRFCUCollectFaultsI` (fault) | `mask:w` | os/rt/src/chrfcu.c:60 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chRFCUGetAndClearFaultsI` (fault) | `mask:w` | os/rt/src/chrfcu.c:79 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chTraceWrite` (trace) | `up1:p up2:p` | os/rt/src/chtrace.c:227 | source only |
| `chTraceWriteI` (trace) | `up1:p up2:p` | os/rt/src/chtrace.c:205 | source only |
| `chTraceSuspend` (trace) | `mask:w` | os/rt/src/chtrace.c:255 | source only |
| `chTraceSuspendI` (trace) | `mask:w` | os/rt/src/chtrace.c:241 | source only |
| `chTraceResume` (trace) | `mask:w` | os/rt/src/chtrace.c:283 | source only |
| `chTraceResumeI` (trace) | `mask:w` | os/rt/src/chtrace.c:269 | source only |
| `chThdCreateStatic` (ENTRY only) | `wsp:p size:w prio:w pf:p arg:p` | os/rt/src/chthreads.c:329 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreateFromHeap` (ENTRY only) | `heapp:p size:w name:p prio:w pf:p arg:p` | os/rt/src/chdynamic.c:82 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |
| `chThdCreateFromMemoryPool` (ENTRY only) | `mp:p name:p prio:w pf:p arg:p` | os/rt/src/chdynamic.c:137 | chibios-vehicle-O0, chibios-vehicle-O2, chibios-vehicle-lto |

Services without an API row:

| symbol | reason | definition |
| --- | --- | --- |
| `chDelegateCallVeneer` | variadic | os/oslib/src/chdelegates.c:158 |

| LAYER row | resolved pair | forwards | evidence |
| --- | --- | --- | --- |
| `call chCondWait chCondWaitS` | `chCondWait` → `chCondWaitS` | yes | chCondWait calls chCondWaitS at os/rt/src/chcond.c:183 |
| `call chCondWaitTimeout chCondWaitTimeoutS` | `chCondWaitTimeout` → `chCondWaitTimeoutS` | yes | chCondWaitTimeout calls chCondWaitTimeoutS at os/rt/src/chcond.c:261 |
| `call chGuardedPoolAllocTimeout chGuardedPoolAllocTimeoutS` | `chGuardedPoolAllocTimeout` → `chGuardedPoolAllocTimeoutS` | yes | chGuardedPoolAllocTimeout calls chGuardedPoolAllocTimeoutS at os/oslib/src/chmempools.c:307 |
| `call chMBFetchTimeout chMBFetchTimeoutS` | `chMBFetchTimeout` → `chMBFetchTimeoutS` | yes | chMBFetchTimeout calls chMBFetchTimeoutS at os/oslib/src/chmboxes.c:419 |
| `call chMBPostAheadTimeout chMBPostAheadTimeoutS` | `chMBPostAheadTimeout` → `chMBPostAheadTimeoutS` | yes | chMBPostAheadTimeout calls chMBPostAheadTimeoutS at os/oslib/src/chmboxes.c:294 |
| `call chMBPostTimeout chMBPostTimeoutS` | `chMBPostTimeout` → `chMBPostTimeoutS` | yes | chMBPostTimeout calls chMBPostTimeoutS at os/oslib/src/chmboxes.c:169 |
| `call chMtxLock chMtxLockS` | `chMtxLock` → `chMtxLockS` | yes | chMtxLock calls chMtxLockS at os/rt/src/chmtx.c:126 |
| `call chMtxTryLock chMtxTryLockS` | `chMtxTryLock` → `chMtxTryLockS` | yes | chMtxTryLock calls chMtxTryLockS at os/rt/src/chmtx.c:261 |
| `call chMtxUnlockAll chMtxUnlockAllS` | `chMtxUnlockAll` → `chMtxUnlockAllS` | yes | chMtxUnlockAll calls chMtxUnlockAllS at os/rt/src/chmtx.c:534 |
| `call chSemWait chSemWaitS` | `chSemWait` → `chSemWaitS` | yes | chSemWait calls chSemWaitS at os/rt/src/chsem.c:173 |
| `call chSemWaitTimeout chSemWaitTimeoutS` | `chSemWaitTimeout` → `chSemWaitTimeoutS` | yes | chSemWaitTimeout calls chSemWaitTimeoutS at os/rt/src/chsem.c:234 |
| `call chThdExit chThdExitS` | `chThdExit` → `chThdExitS` | yes | chThdExit calls chThdExitS at os/rt/src/chthreads.c:484 |
| `call chThdResume chThdResumeS` | `chThdResume` → `chThdResumeS` | yes | chThdResume calls chThdResumeS at os/rt/src/chthreads.c:843 |
| `call chBSemWait chSemWait` | `chBSemWait` → `chSemWait` | yes | chBSemWait calls chSemWait at os/oslib/include/chbsem.h:143; the object pointer is the address of binary_semaphore_t's only member sem (os/oslib/include/chbsem.h:76), the same word |
| `call chBSemWaitS chSemWaitS` | `chBSemWaitS` → `chSemWaitS` | yes | chBSemWaitS calls chSemWaitS at os/oslib/include/chbsem.h:162; the object pointer is the address of binary_semaphore_t's only member sem (os/oslib/include/chbsem.h:76), the same word |
| `call chBSemWaitTimeout chSemWaitTimeout` | `chBSemWaitTimeout` → `chSemWaitTimeout` | yes | chBSemWaitTimeout calls chSemWaitTimeout at os/oslib/include/chbsem.h:214; the object pointer is the address of binary_semaphore_t's only member sem (os/oslib/include/chbsem.h:76), the same word |
| `call chBSemWaitTimeoutS chSemWaitTimeoutS` | `chBSemWaitTimeoutS` → `chSemWaitTimeoutS` | yes | chBSemWaitTimeoutS calls chSemWaitTimeoutS at os/oslib/include/chbsem.h:189; the object pointer is the address of binary_semaphore_t's only member sem (os/oslib/include/chbsem.h:76), the same word |
| `call chFifoTakeObjectTimeout chGuardedPoolAllocTimeout` | `chFifoTakeObjectTimeout` → `chGuardedPoolAllocTimeout` | yes | chFifoTakeObjectTimeout calls chGuardedPoolAllocTimeout at os/oslib/include/chobjfifos.h:216; the object pointer is the address of objects_fifo_t's first member free (os/oslib/include/chobjfifos.h:84), the same word |
| `call chFifoTakeObjectTimeoutS chGuardedPoolAllocTimeoutS` | `chFifoTakeObjectTimeoutS` → `chGuardedPoolAllocTimeoutS` | yes | chFifoTakeObjectTimeoutS calls chGuardedPoolAllocTimeoutS at os/oslib/include/chobjfifos.h:195; the object pointer is the address of objects_fifo_t's first member free (os/oslib/include/chobjfifos.h:84), the same word |
| `call chJobGetTimeout chGuardedPoolAllocTimeout` | `chJobGetTimeout` → `chGuardedPoolAllocTimeout` | yes | chJobGetTimeout calls chGuardedPoolAllocTimeout at os/oslib/include/chjobs.h:217; the object pointer is the address of jobs_queue_t's first member free (os/oslib/include/chjobs.h:81), the same word |
| `call chJobGetTimeoutS chGuardedPoolAllocTimeoutS` | `chJobGetTimeoutS` → `chGuardedPoolAllocTimeoutS` | yes | chJobGetTimeoutS calls chGuardedPoolAllocTimeoutS at os/oslib/include/chjobs.h:196; the object pointer is the address of jobs_queue_t's first member free (os/oslib/include/chjobs.h:81), the same word |
| `call chEvtBroadcastFlags chEvtBroadcastFlagsI` | `chEvtBroadcastFlags` → `chEvtBroadcastFlagsI` | yes | chEvtBroadcastFlags calls `chEvtBroadcastFlagsI(esp, flags)` at os/rt/src/chevents.c:383 |
| `call chGuardedPoolAllocTimeoutS chSemWaitTimeoutS` | `chGuardedPoolAllocTimeoutS` → `chSemWaitTimeoutS` | yes | chGuardedPoolAllocTimeoutS calls `chSemWaitTimeoutS(&gmp->sem, timeout)` at os/oslib/src/chmempools.c:279; the semaphore is guarded_memory_pool_t's first member sem (os/oslib/include/chmempools.h:78), the same word |
| `call chMsgWaitTimeout chMsgWaitTimeoutS` | `chMsgWaitTimeout` → `chMsgWaitTimeoutS` | yes | chMsgWaitTimeout calls `chMsgWaitTimeoutS(timeout)` at os/rt/include/chmsg.h:132 |
| `inward chMBPostTimeoutS chThdEnqueueTimeoutS` | `chMBPostTimeoutS` → `chThdEnqueueTimeoutS` | no | chMBPostTimeoutS calls `chThdEnqueueTimeoutS(&mbp->qw, timeout)` at os/oslib/src/chmboxes.c:222: the timeout moves from parameter 2 to 1 |
| `inward chMBPostAheadTimeoutS chThdEnqueueTimeoutS` | `chMBPostAheadTimeoutS` → `chThdEnqueueTimeoutS` | no | chMBPostAheadTimeoutS calls `chThdEnqueueTimeoutS(&mbp->qw, timeout)` at os/oslib/src/chmboxes.c:347: the timeout moves from parameter 2 to 1 |
| `inward chMBFetchTimeoutS chThdEnqueueTimeoutS` | `chMBFetchTimeoutS` → `chThdEnqueueTimeoutS` | no | chMBFetchTimeoutS calls `chThdEnqueueTimeoutS(&mbp->qr, timeout)` at os/oslib/src/chmboxes.c:472: the timeout moves from parameter 2 to 1 |
| `inward chPipeWriteTimeout chThdSuspendTimeoutS` | `chPipeWriteTimeout` → `chThdSuspendTimeoutS` | no | chPipeWriteTimeout calls `chThdSuspendTimeoutS(&pp->wtr, timeout)` at os/oslib/src/chpipes.c:299 when the pipe is full: the timeout moves from parameter 3 to 1 |
| `inward chPipeReadTimeout chThdSuspendTimeoutS` | `chPipeReadTimeout` → `chThdSuspendTimeoutS` | no | chPipeReadTimeout calls `chThdSuspendTimeoutS(&pp->rtr, timeout)` at os/oslib/src/chpipes.c:364 when the pipe is empty: the timeout moves from parameter 3 to 1 |
| `inward chCondWaitTimeoutS chSchGoSleepTimeoutS` | `chCondWaitTimeoutS` → `chSchGoSleepTimeoutS` | no | chCondWaitTimeoutS calls `chSchGoSleepTimeoutS(CH_STATE_WTCOND, timeout)` at os/rt/src/chcond.c:311: the state takes parameter 0 |
| `inward chMsgWaitTimeoutS chSchGoSleepTimeoutS` | `chMsgWaitTimeoutS` → `chSchGoSleepTimeoutS` | no | chMsgWaitTimeoutS calls `chSchGoSleepTimeoutS(CH_STATE_WTMSG, timeout)` at os/rt/src/chmsg.c:159: the timeout moves from parameter 0 to 1 |
