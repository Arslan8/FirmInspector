# FirmInspector

FirmInspector recovers RTOS identity, configuration, tasks, kernel objects and task-to-object relationships from linked firmware. On a supported FreeRTOS target it can also observe which task sends, receives, waits or signals on each object instance. It uses pyelftools for ELF and optional DWARF and Capstone for Thumb decoding. Static inspection requires Python 3.11 or newer. The optional execution modes use QEMU and GDB.

```sh
python -m pip install .
firminspector inspect firmware.elf -o profile.json
firminspector inspect firmware.elf --no-dwarf -o profile-no-debug.json
```

The JSON binds its facts to the SHA-256 of the input. `rtos.family` contains an inferred family or null. `configuration` contains values and their supporting evidence. `workload.tasks` and `workload.semaphores` describe linked declarations and decoded calls. The same interface is available in Python.

```python
from firminspector import inspect_firmware
profile = inspect_firmware("firmware.elf", use_dwarf=False)
for task in profile["workload"]["tasks"]:
    print(task.get("name"), task.get("priority"), task["api"], hex(task["site"]))
```

## Inspect the workload

`workload.object_graph` identifies object creations and declarations, operations, and the tasks that can reach those operations. Each relationship carries the task registration, operation, object, operand role and the dataflow evidence connecting them. The report keeps unresolved uses and mutable-handle candidates visible. The following example lists static relationships on a linked ELF.

```python
graph = profile["workload"]["object_graph"]
objects = {o["site"]: o for o in graph["objects"]}
for use in graph["relationships"]:
    obj = objects.get(use["object_site"])
    if obj:
        print(use["task_name"], use["operation"], obj["kind"], hex(obj["site"]), use["object_resolution"])
```

On a runnable FreeRTOS Cortex-M3 MPS2-AN385 ELF with kernel function symbols and matching task DWARF, the observer records the running actor and the actual handle passed at an API call. The report distinguishes constructor sites from individual objects and attempted operations from matched returns.

```sh
firminspector observe-workload firmware.elf --max-events 256 --timeout 12 -o workload.json
```

The FreeRTOS PollQ example creates a queue with ten two-byte entries. `QProdNB` sends to that queue, `QConsNB` receives from it, and the kernel timer queue has a separate identity. The evidence, measured coverage for FreeRTOS, ThreadX and Zephyr, and exact reproduction commands are available in the workload study. [Workload relationships and evaluation](tests/evaluation/workload_graph/README.md)

## Explore the workload in your browser

Save the full machine-readable inspection as JSON. Generate one offline HTML file from that same JSON to explore the graph, object summaries and evidence in a browser.

```sh
firminspector inspect firmware.axf -o firmware.json
firminspector visualize firmware.json -o firmware.html
```

Use the JSON as input to downstream tools. You can regenerate the HTML from any saved `inspect`, `observe-workload`, or `observe-tasks` report.

Reports with relationships open in **Graph**. Producers appear on the left, shared objects in the middle, and consumers on the right. In FreeRTOS PollQ, `QProdNB` sends to the queue from the left and `QConsNB` reads it from the right. Actors that only create, configure or synchronize appear above the objects. An actor that both produces and consumes appears once with both roles.

Select a connection to inspect its operations and evidence. Arrows point from the caller to the target, so a receive arrow points from the consumer back to its queue.

In static reports an object represents a creation site or declaration. An allocation site can execute zero times or many times. Queue details show the creating function, recovered handle names and linked operations. A kernel API can use an identified queue even when its calling task is unknown. A registered task can contain call sites even when the scheduler never starts. When a direct non-returning call blocks `main`'s scheduler call, the report shows the call chain and stop address.

Use **Workload** to drill into a single task or object, or **All relationships** for a searchable table. Static reports distinguish direct links, mutable-handle candidates and unresolved uses. Execution reports show observed actors and outcomes within the recorded window. Task-dispatch reports open on the recorded contexts. To add the Graph tab to an older HTML export, run `visualize` again on the saved JSON.

The command also accepts a gzip-compressed report. Omitting `-o` writes the HTML beside the input, for example `profile.json.gz` becomes `profile.html`.

## Observe task dispatch

On a runnable FreeRTOS Cortex-M3 MPS2-AN385 ELF, the following command examines saved task-entry pointers and observes context restoration using stock QEMU and a Python-enabled GDB. It accepts a stripped ELF and launches GDB without firmware symbols or DWARF.

```sh
firminspector observe-tasks firmware.elf --max-dispatches 64 --timeout 20 -o dispatch.json
```

`startup_candidates` records initialized contexts found at first scheduler start. `observed_tasks` records entry PCs actually reached with the corresponding current task, stack pointer and processor mode. Several tasks can share one entry routine. Later selection of a context whose startup record was unavailable appears separately. The process exits with 0 for a completed observation window, 3 for a timeout with partial evidence, and 2 for unsupported inputs or observation errors. [Method, supported layouts and evaluation](tests/evaluation/dispatch/README.md)

## What the report establishes

- **Family.** The inspector uses kernel implementation names, SDK code matches, distinctive boot banners and, for Zephyr, combinations of linker-defined iterable sections. FreeRTOS SDK code matches can also be corroborated by vector-referenced SVC and PendSV handlers that restore through the same current-task pointer. It reports the evidence for each candidate. Conflicting qualified families produce an ambiguous result. Family recognition and detailed workload recovery have different coverage.
- **Configuration.** For FreeRTOS, the inspector can recover `configMAX_PRIORITIES` from the ready-list array extent and the size of one list. It also recognizes linked tick width, heap storage extent and positively identified upstream feature-gated APIs. Optional DWARF can recover the task-name field size. Zephyr exposes selected numeric Kconfig values as absolute linker symbols in many builds. Missing fields are unknown. A linked heap array size measures that array. Tick width is expressed in bits.
- **Workload.** Supported Cortex-M registration calls have a site PC and a target with ABI evidence. The inspector can recover constant arguments forwarded through known direct callers. A specialized FreeRTOS analysis also recognizes a dynamic constructor when it shares task initialization and ready-list insertion with an identified static constructor. The priority at a create call is the *requested initial priority*. The kernel can clamp it, and a task’s priority can change. Indirect calls and arguments computed at runtime can be missed. The inspector distinguishes semaphores, mutexes, ordinary queues and unclassified queue constructors. Supported Zephyr iterable tables supply linked declarations. When a linker section name is gone, the inspector can recognize a unique whole output section by its record layout and validated pointers. The report identifies this weaker source of type evidence as `unique_section_layout`. A raw flash image that has lost these boundaries may supply no table evidence.
- **Counts and equality.** `task_site_count` counts identified direct dynamic creation sites. `static_tables.threads.count` counts the records in one decoded Zephyr table. `runtime_task_count` and `runtime_semaphore_count` stay null in a static inspection. `observed_same_initial_priority` describes the reported task rows, and remains null with fewer than two tasks or any unknown priority. A creation site can run repeatedly, never run, or fail. A separate, optional FreeRTOS debugger census enumerates actual task lists at a checkpoint. [Census method](tests/evaluation/census/README.md)
- **Machine coverage.** Family evidence from names and banners can be read on multiple ELF architectures. The shipped machine-code libraries, argument analysis and static initializer layouts target 32-bit little-endian Cortex-M Thumb. Exact signatures mask relocations. Additional FreeRTOS signatures also mask individual operand bits observed to vary in independently configured SDK builds and check the relationships between direct call targets. Inlining, cloning and differing kernel build settings can prevent a match. A specialized ChibiOS function matched the wrong source name in this evaluation. Flat deployment images require a known flash map and container format. The field study uses GNU binutils to wrap supported payloads at release addresses. [Deployment images](tests/evaluation/field/README.md)

Removing DWARF leaves an ordinary symbol table in many ELFs. Full stripping can still leave semantic section names. The evaluation includes both conventional stripping and a separate condition that erases application-specific section names while checking the allocated bytes and addresses.

## Reference libraries

The package includes kernel fingerprints from independent builds of FreeRTOS, Zephyr, RIOT and ChibiOS. No evaluation application ELF contributed a signature. A known board configuration can improve matching even across adjacent kernel releases. Additional SDK libraries are optional.

```sh
python scripts/build_signatures.py /path/to/FreeRTOS-Kernel \
  --config /path/to/sdk/FreeRTOSConfig.h -o freertos-sdk.json
firminspector inspect stripped.elf --no-dwarf --signatures freertos-sdk.json -o profile.json
```

[Version-transfer measurements and reproduction](tests/evaluation/versions/README.md)

### Kernel catalog

Kernel identities, services, task-entry and timeout operands, parameter lists and wrapper layers are row files in `src/firminspector/linked/catalog`. FirmBOLT's LLVM plugin reads the same files. [Catalog notes](docs/catalog/README.md) · [Evidence for each row](docs/catalog/apis-evidence.md)

### Function origins for rewritten images

The Cortex-M FreeRTOS discovery API accepts optional records describing copied functions. A caller that produces rewritten ELFs owns its metadata format and supplies a decoder to `load_guest_image(path, origin_provider=decoder)` in `firminspector.linked.freertos.discovery.image`. The decoder receives a pyelftools `ELFFile` and yields `FunctionOrigin` records from `firminspector.linked.common.origins`. The loader matches each record to a linked function by symbol name and start address. Ordinary ELF discovery uses the standard image information directly.

## Evaluation

Version 0.3.0 evaluates task-to-object relationships separately from registration fields. [Workload graph study](tests/evaluation/workload_graph/README.md)

Version 0.2.1 recovered all previously scored task and semaphore registration or declaration fields on the 63 FreeRTOS and 18 Zephyr primary builds with DWARF. The earlier evaluation also checks firmware that changes a task name before registration. [Dataflow results and reproduction](tests/evaluation/accuracy/dataflow.md)

Version 0.2 measurements compare stripped task and semaphore recovery against the published 0.1 engine. [Accuracy report and reproduction](tests/evaluation/accuracy/README.md)

The original evaluation covered 284 distinct input artifacts, including rebuilds of applications across boards, compiler levels, configurations and kernel versions. The main matrix, separate field holdout, kernel-version experiments and debugger censuses have individual denominators. [Evaluation report](tests/evaluation/README.md) · [Main matrix reproduction](tests/evaluation/reproduce.md) · [ThreadX holdout](tests/evaluation/middleware/README.md)

```sh
python -m pip install pytest
python -m pytest -q
```

To include the offline graph interaction tests, install Playwright and its Chromium browser before running pytest.

```sh
python -m pip install playwright
python -m playwright install --with-deps chromium
```
