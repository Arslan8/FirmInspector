# Recovering RTOS workloads

A workload includes the tasks, the kernel objects they use, the operations they perform and the direction of communication. FirmInspector 0.3.0 produces a static graph from the ELF. A separate FreeRTOS observer records the task or exception that actually passed each handle during an execution window. The two reports have different units of identity.

## Reading a report

In the static report, `workload.object_graph.objects` contains creation sites or verified storage declarations. Attributes can include queue capacity and item size, stream-buffer size and trigger level, and timer period and callback. Unknown arguments are omitted. An unclassified FreeRTOS queue or stream constructor stays unclassified when its type discriminator is unavailable. A storage declaration alone establishes where a control block can live.

Each operation has an instruction address, API, action and handle operand roles. Each relationship identifies the task registration and entry, operation site, object site, and the call path and handle evidence. Registrations sharing an entry can use different arguments. A constructor return or an address supplied for a control block can connect a particular use to a creation site. A mutable global, stack field, parameter spill or heap-allocated task parameter field can have another value on a later invocation. Such connections are labeled `*_candidate`. The report preserves unresolved operands and traversal limits. Possible uses on unexecuted paths and multiple producers at one site need independent verification before they guide a rewrite.

The execution report gives a successful constructor return its own instance ID. It records handle lifetimes, current TCB and generation, exception number, operation, role, and matched returns. A request can block, fail or have its return fall outside the window. Queue sets have separate member and set operands. Notifications have separate task destinations and indices where available. Timer commands can request deferred work. A sender requesting a notification gives no evidence that its destination consumed it.

| Target | Static coverage on Cortex-M | Independent checks |
| --- | --- | --- |
| FreeRTOS | Queues and queue sets, binary/counting semaphores, mutexes, stream/message buffers, event groups, timers, task notifications | Numeric direct-call audit, reviewed application sources and bounded execution of the original firmware |
| Eclipse ThreadX | Queues, semaphores, mutexes, event flags, timers, byte and block pools | Kernel registries at first dispatch on 14 builds and source-level thread/object uses on the upstream sample |
| Zephyr | Recognized static thread/semaphore declarations and linked kernel APIs for semaphores, mutexes, message queues, queues, events, pipes and timers. Matching variable type, symbol, size and address can identify storage | Opposite semaphore directions through one common helper on two builds of the synchronization sample |

Family-specific API catalogs specify the individual entry points. Coverage varies with kernel version, linking, inlining and available symbols. The execution observer requires a single supported FreeRTOS Cortex-M3 MPS2-AN385 ELF, identifiable kernel entries, matching kernel DWARF and 16- or 32-bit ticks. A stripped ELF can be inspected statically. Other architectures, RTOS families, indirect callbacks, private kernel-field accesses, and inline or unrecognized APIs can leave relationships unknown. ThreadX pool release receives a payload pointer and leaves ownership unresolved. An absence of reported uses cannot establish that an object has a single user.

## What the firmware did

| Upstream workload | Actor | Observed operation and object |
| --- | --- | --- |
| FreeRTOS PollQ | `QProdNB` / `QConsNB` | Send / receive on the same 10-entry queue with two-byte items, distinct from the timer queue |
| FreeRTOS StreamBufferDemo | `StrNonBlkTx` / `StrNonBlkRx` | Send / receive on the same stream buffer |
| FreeRTOS MessageBufferDemo | `NonBlkTx` / `NonBlkRx` | Send / receive on the same message buffer |

Across **58 FreeRTOS builds** (26 upstream demo modules at two optimization levels, plus six configuration variants), stock QEMU recorded **11,303 API entries and 296 object instances**. Tasks interacted with 224 of those objects in 45 builds. There were **354 distinct task-instance/object-instance pairs**, comprising 94 timer, 93 queue, 58 event-group, 35 stream-buffer, 22 binary-semaphore, 18 message-buffer, 10 counting-semaphore, 10 mutex, 10 recursive-mutex, and 4 queue-set pairs. Adding action and operand role gives 686 distinct outermost task edges. The observer counted 88 notification edges separately, including nested operations.

Of 58 runs, 41 reached the 256-entry limit, 15 timed out with partial evidence and two integer-only builds had no separately identifiable supported object API. Across the windows, 33 handle operands remained unresolved and 131 call returns fell outside observation. All 45 calls through `FromISR` APIs in this campaign actually executed in task context. As a separate stimulus, the upstream StreamBufferInterrupt demo's documented periodic sender was connected to the board tick hook. In that run SysTick made six sends to the same stream buffer on which `StrIntRx` made 25 receive requests. None of the supplemental events contribute to the 58-build totals. [Per-image evidence, hashes, limits and supplemental run](results/observations.json.gz)

## Static accuracy

GNU objdump, nm and addr2line independently identify direct application transfers to the supported public object API families in the 58 FreeRTOS builds. The comparison requires the instruction PC, numeric destination, API name, family and create/use classification to match. The DWARF-bearing originals matched **161/161 creation sites and 1,308/1,308 operation sites**. GNU fully stripped copies matched **105/161 and 166/1,308** respectively. Neither condition added an extra application site. The independent unit here is a machine call or tail branch, including multiple sites from a source operation. This assessment does not cover inlined operations, dynamic object counts or the correctness of every scalar argument. Kernel and harness sites are scored separately in the data. [Per-site inventory](results/static-sites.json.gz)

For task attribution we compare distinct observed combinations of task name, use PC, action, operand role, constructor PC and kind. The same use PC can receive multiple objects. Static task names are compared using the kernel's stored-name width. The scoring includes known handles in outermost task calls with a comparable use PC and creation PC. Nested calls, notifications without an object operand, and ambiguous runtime actors are listed separately. The observation and static analysis share API decoding. An independent source audit checks directions and object identities. A bounded execution can measure recall of witnessed relationships. It cannot establish corpus-wide precision for static paths it never exercises. [Per-witness comparison](results/edge-comparison.json.gz)

| FreeRTOS relationships seen in execution | Original ELF with DWARF | Fully stripped ELF |
| --- | ---: | ---: |
| Site-specific relationships matched with direct handle/address evidence | 284 / 899 (31.6%) | 44 / 899 (4.9%) |
| Additional matches depending on a mutable-handle candidate | 480 / 899 (53.4%) | 87 / 899 (9.7%) |
| Total witnessed relationships matched | **764 / 899 (85.0%)** | **131 / 899 (14.6%)** |
| Task/action/creator combinations matched by at least one use site, including candidates | 349 / 423 (82.5%) | 71 / 423 (16.8%) |

Of the 135 outstanding intact-ELF witnesses, 64 involve the same EventGroupsDemo global being overwritten by two different creation sites. The static graph exposes both possible producers. Another 24 lack a direct task path, including indirect timer callbacks and a switch-dispatched helper. Twenty-two read slots without an identified writer, 21 have unknown handles, and four have ambiguous task names. QueueSet, for example, initializes an indexed array of handles and receives a handle back from the kernel's set selector. With stripping, 722 of 899 witnesses lack an identified operation site. These are limits of the graph supplied to the optimizer. Its evidence cannot establish exclusive task ownership.

When BlockQ stores a handle inside a heap-allocated task parameter struct, the inspector follows the field back to its writer. The evidence identifies the allocation PC of the parameter block, its size, the field offset, and the writer. Repeated allocations from one site still share a static identity. In the independent manual source check, 38/38 selected uses across nine builds matched on actor registration, operation source line and direction, object kind, and control block or constructor identity. Of those, 28 had direct evidence and ten depended on a mutable handle. Fully stripped copies yielded two candidates out of 38. No extra uses appeared for the selected actors in either condition.

In ThreadX, all 20 live non-thread objects in the available registries across 14 startups matched by kind, control-block address and name. The source audit checks 16 task/use-site/object associations in the official example. Threads 1 and 2 send to and receive from queue 0. Threads 3 and 4 share a semaphore and an entry function. Threads 6 and 7 share a mutex and a different entry function. In Zephyr, thread A takes A's semaphore and gives B's, while thread B takes B's and gives A's, through the same helper. These checks cover those applications and declared providers. [ThreadX registry comparison](results/threadx-objects.json.gz) · [Reviewed source edges](results/source-edges.json.gz)

## Reproduce

Install the project from this checkout. The corpus guide pins the source and compiler, builds each ELF outside the repository, and describes Arm GNU binutils, QEMU and Python-enabled GDB. Use the named originals for GNU ground truth and runtime tracing. The scripts create stripped copies themselves. The source audit checks application source hashes. [Main corpus build](../reproduce.md) · [ThreadX prerequisites](../middleware/README.md)

```sh
WORK=/tmp/firminspector-corpus
OUT=/tmp/firminspector-workload-study
mkdir -p "$OUT"
python -m pip install .
git clone --depth 1 --branch v6.4.2_rel https://github.com/eclipse-threadx/threadx.git "$WORK/threadx-extra"
python evaluation/middleware/build.py "$WORK/threadx-extra" "$WORK/threadx-holdout"
python evaluation/workload_graph/static_sites.py "$WORK" "$OUT/static-sites.json.gz"
python evaluation/workload_graph/threadx.py "$WORK/threadx-holdout" "$OUT/threadx-objects.json.gz"
python evaluation/workload_graph/source_edges.py "$WORK" "$WORK/FreeRTOS" "$OUT/source-edges.json.gz"
python evaluation/workload_graph/observe.py "$WORK" "$OUT/raw" --max-events 256 --timeout 12 --jobs 6
python evaluation/workload_graph/tick_hook.py "$WORK" "$WORK/FreeRTOS" "$WORK/FastDyn" "$OUT/tick"
python evaluation/workload_graph/archive_observations.py "$OUT/raw" "$OUT/observations.json.gz" --tick-hook "$OUT/tick/report.json"
python evaluation/workload_graph/compare_edges.py "$WORK" "$OUT/observations.json.gz" "$OUT/edge-comparison.json.gz"
```

Wall-clock cutoffs and guest scheduling can change the last observed operations. To reproduce the published static attribution score exactly on the original binaries, supply `evaluation/workload_graph/results/observations.json.gz` as the second argument to `compare_edges.py`. The script verifies each ELF's digest. Fresh builds with a different absolute debug-source path may have a different digest. Regenerate observations for those ELFs.
