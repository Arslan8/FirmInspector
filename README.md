# FirmInspector

FirmInspector is a standalone, offline tool for recovering RTOS identity, configuration, task registrations and synchronization objects from linked firmware. It uses pyelftools for ELF and optional DWARF, Capstone for Thumb decoding, and the linked-image analyses extracted from FirmBOLT. The CLI requires Python 3.11 or newer and runs independently of FirmBOLT, QEMU and GDB.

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

## What the report establishes

- **Family.** The inspector uses kernel implementation names, SDK code matches, distinctive boot banners and, for Zephyr, combinations of linker-defined iterable sections. It reports the evidence for each candidate. Conflicting qualified families produce an ambiguous result. Family recognition and detailed workload recovery have different coverage.
- **Configuration.** For FreeRTOS, the inspector can recover `configMAX_PRIORITIES` from the ready-list array extent and the size of one list. It also recognizes linked tick width, heap storage extent and positively identified upstream feature-gated APIs. Optional DWARF can recover the task-name field size. Zephyr exposes selected numeric Kconfig values as absolute linker symbols in many builds. Missing fields are unknown. A linked heap array size measures that array. Tick width is expressed in bits.
- **Workload.** Supported Cortex-M API calls have a site PC, known function identity and recovered arguments. The priority at a create call is the *requested initial priority*. The kernel can clamp it, and a task’s priority can change. Indirect calls and arguments computed at runtime can be missed. The inspector distinguishes semaphores, mutexes, ordinary queues and unclassified queue constructors. Supported Zephyr iterable tables supply linked declarations. To report a table, the records must cover it completely and pass the layout checks.
- **Counts and equality.** `task_site_count` counts identified direct dynamic creation sites. `static_tables.threads.count` counts the records in one decoded Zephyr table. `runtime_task_count` and `runtime_semaphore_count` stay null in a static inspection. `observed_same_initial_priority` describes the reported task rows, and remains null with fewer than two tasks or any unknown priority. A creation site can run repeatedly, never run, or fail. A separate, optional FreeRTOS debugger census enumerates actual task lists at a checkpoint. [Census method](evaluation/census/README.md)
- **Machine coverage.** Family evidence from names and banners can be read on multiple ELF architectures. The shipped machine-code libraries, argument analysis and static initializer layouts target 32-bit little-endian Cortex-M Thumb. Signatures tolerate relocated fields and require the remaining function bytes to match. Inlining, cloning and differing kernel build settings can prevent a match. A specialized ChibiOS function matched the wrong source name in this evaluation. An optimizer needs independent ABI and rewrite-specific proofs. Flat deployment images require a known flash map and container format. The field study uses GNU binutils to wrap supported payloads at release addresses. [Deployment images](evaluation/field/README.md)

Removing DWARF leaves an ordinary symbol table in many ELFs. Full stripping can still leave semantic section names. The evaluation includes both conventional stripping and a separate condition that erases application-specific section names while checking the allocated bytes and addresses.

## Reference libraries and integration

The package includes kernel fingerprints from independent builds of FreeRTOS, Zephyr, RIOT and ChibiOS. No evaluation application ELF contributed a signature. A known board configuration can improve matching even across adjacent kernel releases. Additional SDK libraries are optional.

```sh
python scripts/build_signatures.py /path/to/FreeRTOS-Kernel \
  --config /path/to/sdk/FreeRTOSConfig.h -o freertos-sdk.json
firminspector inspect stripped.elf --no-dwarf --signatures freertos-sdk.json -o profile.json
```

[Version-transfer measurements and reproduction](evaluation/versions/README.md) · [SDK licenses](licenses/)

The FirmBOLT consumer patch uses the extracted library in its normal linked-firmware planning paths. A plan may also reference a saved report with `"inspection": "profile.json"`. FirmBOLT checks image identity and kernel compatibility. FirmLooper independently verifies task registrations before selecting roots. The patch targets FirmBOLT `7be4aa08016479dbab3bc96687adfaab5e3eb230`. [Consumer patch, checks and commands](integration/firmbolt/README.md)

## Evaluation

The evaluation covers 284 distinct input artifacts, including rebuilds of applications across boards, compiler levels, configurations and kernel versions. The main matrix, separate field holdout, kernel-version experiments and debugger censuses have individual denominators. [Evaluation report](EVALUATION.md) · [Main matrix reproduction](evaluation/reproduce.md) · [ThreadX holdout](evaluation/middleware/README.md)

```sh
python -m pip install pytest
python -m pytest -q
```
