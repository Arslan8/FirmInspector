# Post-development ThreadX workload holdout

This holdout uses the Eclipse ThreadX v6.4.2_rel Cortex-M3 GNU example and a fixed list of twenty upstream regression application sources. All use the upstream ThreadX kernel and port assembly. The application set includes threads, timers, semaphores, mutexes, queues and memory pools. Regression applications use a small main that calls `tx_kernel_enter` and exposes their startup definition. The corpus includes one vendor demo and thirteen linked regression applications. These are middleware workloads on one port and kernel version.

Fourteen of the 21 attempted builds linked and reached the first dispatch in stock QEMU MPS2. Five other sources required initialization status provided by ThreadX's larger test controller. Two required the port-specific test-controller type TEST_FLAG. Each attempted source and all failures are preserved in the result. The experiment ends at first scheduler dispatch and does not grade the regression workload's later test assertions.

The RTOS classifier and API inference code remained frozen during this evaluation. Each image underwent ordinary inspection, then GNU `strip --strip-all` and independent inspection of the stripped file. A separate validating debugger stopped the intact twin at the first entry to `_tx_thread_schedule`. It followed the kernel's circular created-object registries for threads, semaphores and mutexes and checked the object IDs, forward and backward links, registered counts and return to the head. This census needs the matching DWARF types. No observed data or test-control labels feed the static analyzer.

| First-dispatch evidence | Original linked | Fully stripped |
|---|---:|---:|
| Correct ThreadX identification | 14/14 | 14/14 |
| Recovered live thread name/priority pairs | 48/62 | 0/62 |
| Recovered live application thread pairs | 48/48 | 0/48 |
| Complete firmware name/priority multiset | 0/14 | 0/14 |

Each image had one system timer thread whose initial priority the named build's analyzer could not recover. The basic-execution regression includes API error cases, including null thread pointers and entry functions. Across linked images, 48 of the 61 complete static name/priority pairs matched an instance at first dispatch. All 13 excess predictions were on that regression. The embedded ThreadX version banner survived stripping. The frozen pack contained no ThreadX-specific stripped-code signatures. This explains the difference between identification and workload recovery.

The independent registries contained 4 counting semaphores and 7 mutexes across the 14 startups. The vendor demo had eight application threads, one timer thread, one counting semaphore, and one mutex at first dispatch. All eight application name/priority pairs and both synchronization sites were recovered on its named ELF. In the mutex error-test image, the binary contained fourteen static mutex creation sites and the registry held five mutexes. Counts refer to this checkpoint.

## Reproduce

Use GNU Arm Embedded GCC 13.2.1, stock QEMU with `-M mps2-an385`, Python-enabled gdb-multiarch, and the installed FirmInspector package. The exact upstream revision is `06dabb0ad0403f59889ce85eeb3d48dbd9d3759b`.

```sh
git clone --depth 1 --branch v6.4.2_rel https://github.com/eclipse-threadx/threadx.git /tmp/threadx-v642
python tests/evaluation/middleware/build.py /tmp/threadx-v642 /tmp/threadx-holdout
python tests/evaluation/middleware/score.py /tmp/threadx-holdout threadx-holdout.json
```

The GNU example supplies linker script, vector table, Cortex-M3 startup and low-level initialization. The regression harness uses 6,144-byte test stacks and newlib's nosys support. Build and score write to the selected external directory. The raw release, build outcomes, ELF hashes, evidence fields and task/object rows are included in `tests/evaluation/results/threadx-holdout.json`.
