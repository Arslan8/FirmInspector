# Vehicle calls that are not catalog services

Each test vehicle lists the kernel calls it makes, per subsystem, in `/data/rtos-build/research/vehicles.json` (`services_called`). Every one of those names is a catalog service, a task creator with an `ENTRY` row, or listed below with the reason it is not catalogued. `tests/test_catalog.py` checks this whenever that file is present. A name written as `a -> b` stands for `b`; otherwise the first identifier is the name.

Kernel versions and source trees are those of [apis-evidence.md](apis-evidence.md). Where a vehicle call is a macro or an always-inline function, the services it expands to are catalogued instead.

| reason | meaning |
| --- | --- |
| macro | A macro or a static object definition. No function exists to call. |
| inline | An always-inline function, or a macro in this configuration. No vehicle ELF has a symbol for it, not even at -O0, so its body is part of its caller. |
| callback | It runs application code as part of its job: a function passed to it, or functions registered for it to run. As a service it would hide that code from the task walk. |
| helper | It reads or writes only its arguments or memory the caller owns (an attribute object, a signal set, a library data structure, time arithmetic, an atomic, or an address computation). It acts on no kernel object and never blocks, so the walk can see its whole body. |
| driver | A device or file operation dispatched through a driver's operation table. What it does depends on the driver, and the walk stops at the indirect call. |
| internal | Kernel-internal: not public API, or port assembly that FirmInspector cannot match. |
| anchor | An RTOS anchor. It stays out of SERVICES so that no constant-argument version can replace its last call and turn off kernel detection on FirmBOLT's output. |
| hook | An application function that the kernel calls, not a service the application calls. |
| entry | It starts no new thread: the calling thread continues into the entry function, so neither ENTRY nor SERVICES describes it. |

## threadx

| symbol | reason | evidence |
| --- | --- | --- |
| `_tx_thread_interrupt_control` | internal | ports/cortex_m3/gnu/src/tx_thread_interrupt_control.S (assembly, st_size 0); declared at common/inc/tx_api.h:1763 |

## zephyr

| symbol | reason | evidence |
| --- | --- | --- |
| `K_THREAD_DEFINE` | macro | include/zephyr/kernel.h:895 (`#define`) |
| `K_SEM_DEFINE` | macro | include/zephyr/kernel.h:3564 (`#define`) |
| `K_MUTEX_DEFINE` | macro | include/zephyr/kernel.h:3267 (`#define`) |
| `K_CONDVAR_DEFINE` | macro | include/zephyr/kernel.h:3410 (`#define`) |
| `K_MSGQ_DEFINE` | macro | include/zephyr/kernel.h:4981 (`#define`) |
| `K_QUEUE_DEFINE` | macro | include/zephyr/kernel.h:2349 (`#define`) |
| `K_FIFO_DEFINE` | macro | include/zephyr/kernel.h:2929 (`#define`) |
| `K_LIFO_DEFINE` | macro | include/zephyr/kernel.h:3056 (`#define`) |
| `K_STACK_DEFINE` | macro | include/zephyr/kernel.h:3192 (`#define`) |
| `K_PIPE_DEFINE` | macro | include/zephyr/kernel.h:5423 (`#define`) |
| `K_MBOX_DEFINE` | macro | include/zephyr/kernel.h:5269 (`#define`) |
| `K_EVENT_DEFINE` | macro | include/zephyr/kernel.h:2688 (`#define`) |
| `K_POLL_EVENT_STATIC_INITIALIZER` | macro | include/zephyr/kernel.h:6283 (`#define`) |
| `K_TIMER_DEFINE` | macro | include/zephyr/kernel.h:1759 (`#define`) |
| `K_MEM_SLAB_DEFINE` | macro | include/zephyr/kernel.h:5594 (`#define`) |
| `K_HEAP_DEFINE` | macro | include/zephyr/kernel.h:5979 (`#define`) |
| `k_fifo_init` | macro | include/zephyr/kernel.h:2726 (`#define`) |
| `k_lifo_init` | macro | include/zephyr/kernel.h:2968 (`#define`) |
| `irq_lock` | macro | include/zephyr/irq.h:259 (`#define`) |
| `irq_unlock` | macro | include/zephyr/irq.h:287 (`#define`) |
| `k_spin_lock` | inline | include/zephyr/spinlock.h:185 (always inline) |
| `k_spin_unlock` | inline | include/zephyr/spinlock.h:303 (always inline) |
| `atomic_inc` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:112 |
| `atomic_add` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:98 |
| `atomic_cas` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:62 |
| `atomic_get` | helper | kernel/atomic_c.c:220 |
| `atomic_or` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:125 |
| `atomic_and` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:139 |
| `atomic_dec` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:119 |
| `atomic_clear` | helper | include/zephyr/arch/xtensa/atomic_xtensa.h:165 |
| `atomic_set_bit` | helper | include/zephyr/sys/atomic.h:209 (static inline) |
| `atomic_test_bit` | helper | include/zephyr/sys/atomic.h:127 (static inline) |
| `atomic_test_and_clear_bit` | helper | include/zephyr/sys/atomic.h:147 (static inline) |
| `k_work_delayable_from_work` | helper | include/zephyr/kernel.h:4527 (static inline) |
| `k_work_queue_thread_get` | helper | include/zephyr/kernel.h:4550 (static inline) |
| `k_thread_foreach` | callback | kernel/thread_monitor.c:80; thread_foreach_helper calls user_cb for every thread (:67) |
| `k_thread_foreach_unlocked` | callback | kernel/thread_monitor.c:87; thread_foreach_helper calls user_cb for every thread (:70) |
| `k_work_queue_run` | callback | kernel/work.c:782; at :809 it runs work_queue_main, and so every submitted handler, on the calling thread |
| `k_thread_user_mode_enter` | entry | kernel/thread.c:837; the calling thread continues into entry, so as a service it would hide the entry function's code |
| `k_sys_fatal_error_handler` | hook | kernel/fatal.c:37 (weak default; the application overrides it) |

## rtthread

| symbol | reason | evidence |
| --- | --- | --- |
| `rt_object_init` | anchor | `RTOS(rtthread, ...)` in services.def |
| `rt_object_detach` | anchor | `RTOS(rtthread, ...)` in services.def |
| `rt_object_for_each` | callback | src/object.c:634; it calls iter for every object of a class (:660) |
| `rt_custom_object_destroy` | callback | src/object.c:795; at :805 it calls the destroy function that rt_custom_object_create stored (:782) |
| `rt_device_register` | driver | components/drivers/core/device.c:67 |
| `rt_device_find` | driver | components/drivers/core/device.c:122 |
| `rt_device_init` | driver | components/drivers/core/device.c:186 |
| `rt_device_open` | driver | components/drivers/core/device.c:222 |
| `rt_device_set_rx_indicate` | driver | components/drivers/core/device.c:445 |
| `rt_device_write` | driver | components/drivers/core/device.c:380 |
| `rt_device_read` | driver | components/drivers/core/device.c:337 |
| `rt_device_control` | driver | components/drivers/core/device.c:419 |
| `rt_device_close` | driver | components/drivers/core/device.c:292 |
| `rt_device_unregister` | driver | components/drivers/core/device.c:102 |
| `rt_device_create` | driver | components/drivers/core/device.c:138 |
| `rt_ringbuffer_init` | helper | components/drivers/ipc/ringbuffer.c:37 |
| `rt_ringbuffer_put` | helper | components/drivers/ipc/ringbuffer.c:63 |
| `rt_ringbuffer_putchar` | helper | components/drivers/ipc/ringbuffer.c:312 |
| `rt_ringbuffer_put_force` | helper | components/drivers/ipc/ringbuffer.c:116 |
| `rt_ringbuffer_putchar_force` | helper | components/drivers/ipc/ringbuffer.c:345 |
| `rt_ringbuffer_get` | helper | components/drivers/ipc/ringbuffer.c:177 |
| `rt_ringbuffer_getchar` | helper | components/drivers/ipc/ringbuffer.c:386 |
| `rt_ringbuffer_peek` | helper | components/drivers/ipc/ringbuffer.c:276 |
| `rt_ringbuffer_get_direct` | helper | components/drivers/ipc/ringbuffer.c:233 |
| `rt_ringbuffer_data_len` | helper | components/drivers/ipc/ringbuffer.c:418 |
| `rt_ringbuffer_get_size` | helper | components/drivers/include/ipc/ringbuffer.h:91 (static inline) |
| `rt_ringbuffer_reset` | helper | components/drivers/ipc/ringbuffer.c:445 |
| `rt_ringbuffer_create` | helper | components/drivers/ipc/ringbuffer.c:465 |
| `rt_ringbuffer_destroy` | helper | components/drivers/ipc/ringbuffer.c:497 |
| `rt_rbb_init` | helper | components/drivers/ipc/ringblk_buf.c:26 |
| `rt_rbb_blk_alloc` | helper | components/drivers/ipc/ringblk_buf.c:169 |
| `rt_rbb_blk_put` | helper | components/drivers/ipc/ringblk_buf.c:278 |
| `rt_rbb_blk_get` | helper | components/drivers/ipc/ringblk_buf.c:295 |
| `rt_rbb_blk_free` | helper | components/drivers/ipc/ringblk_buf.c:364 |
| `rt_rbb_blk_size` | helper | components/drivers/ipc/ringblk_buf.c:335 |
| `rt_rbb_blk_buf` | helper | components/drivers/ipc/ringblk_buf.c:350 |
| `rt_rbb_get_buf_size` | helper | components/drivers/ipc/ringblk_buf.c:598 |
| `rt_rbb_next_blk_queue_len` | helper | components/drivers/ipc/ringblk_buf.c:541 |
| `rt_rbb_blk_queue_get` | helper | components/drivers/ipc/ringblk_buf.c:404 |
| `rt_rbb_blk_queue_len` | helper | components/drivers/ipc/ringblk_buf.c:479 |
| `rt_rbb_blk_queue_buf` | helper | components/drivers/ipc/ringblk_buf.c:502 |
| `rt_rbb_blk_queue_free` | helper | components/drivers/ipc/ringblk_buf.c:516 |
| `rt_rbb_create` | helper | components/drivers/ipc/ringblk_buf.c:63 |
| `rt_rbb_destroy` | helper | components/drivers/ipc/ringblk_buf.c:101 |

## nuttx

| symbol | reason | evidence |
| --- | --- | --- |
| `posix_spawnattr_init` | helper | libs/libc/spawn/lib_psa_init.c:57 |
| `posix_spawnattr_setflags` | helper | libs/libc/spawn/lib_psa_setflags.c:53 |
| `posix_spawnattr_setschedparam` | helper | libs/libc/spawn/lib_psa_setschedparam.c:55 |
| `posix_spawnattr_setstacksize` | helper | libs/libc/spawn/lib_psa_setstacksize.c:55 |
| `posix_spawnattr_destroy` | helper | libs/libc/spawn/lib_psa_destroy.c:57 |
| `pthread_attr_init` | helper | libs/libc/pthread/pthread_attr_init.c:72 |
| `pthread_attr_destroy` | helper | libs/libc/pthread/pthread_attr_destroy.c:54 |
| `pthread_attr_setinheritsched` | helper | libs/libc/pthread/pthread_attr_setinheritsched.c:58 |
| `pthread_attr_setschedpolicy` | helper | libs/libc/pthread/pthread_attr_setschedpolicy.c:56 |
| `pthread_attr_setschedparam` | helper | libs/libc/pthread/pthread_attr_setschedparam.c:55 |
| `pthread_attr_setstacksize` | helper | libs/libc/pthread/pthread_attr_setstacksize.c:52 |
| `pthread_attr_setstack` | helper | libs/libc/pthread/pthread_attr_setstack.c:53 |
| `pthread_attr_setdetachstate` | helper | libs/libc/pthread/pthread_attr_setdetachstate.c:49 |
| `pthread_mutexattr_init` | helper | libs/libc/pthread/pthread_mutexattr_init.c:52 |
| `pthread_mutexattr_settype` | helper | libs/libc/pthread/pthread_mutexattr_settype.c:53 |
| `pthread_mutexattr_gettype` | helper | libs/libc/pthread/pthread_mutexattr_gettype.c:53 |
| `pthread_mutexattr_setprotocol` | helper | libs/libc/pthread/pthread_mutexattr_setprotocol.c:53 |
| `pthread_mutexattr_setrobust` | helper | libs/libc/pthread/pthread_mutexattr_setrobust.c:53 |
| `pthread_mutexattr_destroy` | helper | libs/libc/pthread/pthread_mutexattr_destroy.c:53 |
| `pthread_condattr_init` | helper | libs/libc/pthread/pthread_condattr_init.c:53 |
| `pthread_condattr_setclock` | helper | libs/libc/pthread/pthread_condattr_setclock.c:52 |
| `pthread_condattr_getclock` | helper | libs/libc/pthread/pthread_condattr_getclock.c:53 |
| `pthread_condattr_destroy` | helper | libs/libc/pthread/pthread_condattr_destroy.c:53 |
| `pthread_barrierattr_init` | helper | libs/libc/pthread/pthread_barrierattr_init.c:55 |
| `pthread_barrierattr_destroy` | helper | libs/libc/pthread/pthread_barrierattr_destroy.c:56 |
| `pthread_rwlockattr_init` | helper | libs/libc/pthread/pthread_rwlockattr_init.c:55 |
| `pthread_rwlockattr_destroy` | helper | libs/libc/pthread/pthread_rwlockattr_destroy.c:56 |
| `sigemptyset` | helper | libs/libc/signal/sig_emptyset.c:51 |
| `sigaddset` | helper | libs/libc/signal/sig_addset.c:92 |
| `nxsig_addset` | helper | libs/libc/signal/sig_addset.c:57 |
| `nxsig_delset` | helper | libs/libc/signal/sig_delset.c:57 |
| `sigismember` | helper | libs/libc/signal/sig_ismember.c:95 |
| `nxsig_ismember` | helper | libs/libc/signal/sig_ismember.c:59 |
| `clock_getres` | helper | libs/libc/sched/clock_getres.c:48 |
| `pthread_once` | callback | libs/libc/pthread/pthread_once.c:84 calls init_routine() |
| `exit` | callback | libs/libc/stdlib/lib_exit.c:95; it runs cleanup handlers (tls_cleanup_popall), key destructors (tls_destruct) and the atexit functions (atexit_call_exitfuncs) |
| `pthread_exit` | callback | libs/libc/pthread/pthread_exit.c:56; it runs cleanup handlers (tls_cleanup_popall, :65) and key destructors (tls_destruct, :68) |
| `pthread_cancel` | callback | sched/pthread/pthread_cancel.c:95-102; on itself it calls pthread_exit, and on another thread it runs that thread's cleanup handlers here (tls_cleanup_popall) |
| `pthread_testcancel` | callback | libs/libc/sched/task_testcancel.c:48; its job is to act on a pending cancellation, which calls pthread_exit or exit |
| `pthread_cleanup_pop` | callback | libs/libc/pthread/pthread_cleanup.c:86; with execute != 0 it runs the popped cleanup handler |
| `spin_lock_irqsave` | inline | include/nuttx/spinlock.h:511 (always inline) |
| `spin_unlock_irqrestore` | inline | include/nuttx/spinlock.h:674 (always inline) |
| `spin_lock` | inline | include/nuttx/spinlock.h:242 (always inline) |
| `spin_unlock` | inline | include/nuttx/spinlock.h:402 (always inline) |
| `up_interrupt_context` | inline | arch/arm/include/armv7-m/irq.h:520 (always inline) |
| `work_available` | macro | include/nuttx/wqueue.h:505 (`#define`) |
| `read` | driver | fs/vfs/fs_read.c:346 |
| `write` | driver | fs/vfs/fs_write.c:415 |
| `ioctl` | driver | fs/vfs/fs_ioctl.c:261 |
| `fcntl` | driver | fs/vfs/fs_fcntl.c:336 |
| `close` | driver | fs/inode/fs_files.c:1095 |
| `file_write` | driver | fs/vfs/fs_write.c:200 |
| `file_read` | driver | fs/vfs/fs_read.c:203 |
| `file_close` | driver | fs/vfs/fs_close.c:158 |
| `open` | driver | fs/vfs/fs_open.c:466 |
| `unlink` | driver | fs/vfs/fs_unlink.c:213 |

## rtx5

| symbol | reason | evidence |
| --- | --- | --- |
| `osRtxMemoryInit` | internal | Source/rtx_memory.c:70 |
| `osRtxMemoryAlloc` | internal | Source/rtx_memory.c:105 |
| `osRtxMemoryFree` | internal | Source/rtx_memory.c:174 |

## chibios

| symbol | reason | evidence |
| --- | --- | --- |
| `chThdSleepMilliseconds` | macro | os/rt/include/chthreads.h:263 (`#define`) |
| `chThdSleepMicroseconds` | macro | os/rt/include/chthreads.h:279 (`#define`) |
| `chSysGetRealtimeCounterX` | macro | os/rt/include/chsys.h:292 (`#define`) |
| `chCoreAllocAlignedWithOffset` | macro | os/oslib/include/chmemcore.h:110 (`#define`) |
| `chCoreAllocAlignedWithOffsetI` | macro | os/oslib/include/chmemcore.h:102 (`#define`) |
| `CH_IRQ_PROLOGUE` | macro | os/rt/include/chsys.h:147 (`#define`) |
| `chSchIsPreemptionRequired` | internal | os/rt/src/chschd.c:485 (tagged @special; only the port's IRQ epilogue calls it) |
| `chTimeMS2I` | helper | os/rt/include/chtime.h:330 (static inline) |
| `chTimeS2I` | helper | os/rt/include/chtime.h:309 (static inline) |
| `chTimeUS2I` | helper | os/rt/include/chtime.h:352 (static inline) |
| `chTimeI2MS` | helper | os/rt/include/chtime.h:397 (static inline) |
| `chTimeI2S` | helper | os/rt/include/chtime.h:374 (static inline) |
| `chTimeI2US` | helper | os/rt/include/chtime.h:420 (static inline) |
| `chTimeAddX` | helper | os/rt/include/chtime.h:442 (static inline) |
| `chTimeDiffX` | helper | os/rt/include/chtime.h:461 (static inline) |
| `chTimeIsInRangeX` | helper | os/rt/include/chtime.h:484 (static inline) |
| `chTimeStampDiffX` | helper | os/rt/include/chtime.h:517 (static inline) |
| `chTimeStampAddX` | helper | os/rt/include/chtime.h:501 (static inline) |
| `chTimeStampIsInRangeX` | helper | os/rt/include/chtime.h:552 (static inline) |
| `chFactoryGetSemaphore` | helper | os/oslib/include/chfactory.h:468 (static inline) |
| `chFactoryGetBuffer` | helper | os/oslib/include/chfactory.h:453 (static inline) |
| `chFactoryGetMailbox` | helper | os/oslib/include/chfactory.h:483 (static inline) |
| `chFactoryGetObjectsFIFO` | helper | os/oslib/include/chfactory.h:498 (static inline) |
| `chFactoryGetPipe` | helper | os/oslib/include/chfactory.h:513 (static inline) |
| `chEvtDispatch` | callback | os/rt/src/chevents.c:407 calls handlers[eid](eid) |
| `chDelegateDispatch` | callback | os/oslib/src/chdelegates.c:197 calls the posted veneer |
| `chDelegateDispatchTimeout` | callback | os/oslib/src/chdelegates.c:230 calls the posted veneer |
| `chCacheGetObject` | callback | os/oslib/src/chobjcaches.c:210 calls the cache's writef |
| `chCacheReadObject` | callback | os/oslib/src/chobjcaches.c:457 calls the cache's readf |
| `chCacheWriteObject` | callback | os/oslib/src/chobjcaches.c:485 calls the cache's writef |
| `chJobDispatch` | callback | os/oslib/include/chjobs.h:325; it calls the fetched job's jobfunc (:338) |
| `chJobDispatchTimeout` | callback | os/oslib/include/chjobs.h:366; it calls the fetched job's jobfunc (:380) |
