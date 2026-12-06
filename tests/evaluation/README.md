# How much RTOS and workload information can FirmInspector recover?

The workload graph study measures which tasks use which RTOS objects. Earlier studies cover task dispatch, registration arguments and RTOS identification. The results below record the published 0.1 baseline. [Workload relationships](workload_graph/README.md) · [Registration dataflow](accuracy/dataflow.md) · [Stripped firmware and dispatch](accuracy/README.md)

FirmInspector identified the RTOS in **145/169 (85.8%)** fully stripped RTOS images in the main evaluation. The result on independently selected deployment releases was **3/6 (50%)**. Recovering task priorities and synchronization objects depended more strongly on the available build evidence. In one Nordic release, FirmInspector recovered 11 linked static threads all at priority 14 and 24 static semaphores from a stripped ELF. On eight blind deployment images it recovered zero task or semaphore registration records. These results support using individual evidenced facts to qualify an optimization. They do not establish a complete scheduler model for an arbitrary firmware image.

## Inputs and independent checks

The evaluation covered **284 distinct firmware builds and deployment payloads**. The 174-image primary matrix includes seven RTOS families and five bare-metal controls. A further 88 FreeRTOS builds cover four upstream applications across eleven kernel tags and two optimization levels. The remaining inputs are 14 ThreadX workloads and eight field releases. Repeated compiler profiles, boards and kernel versions are deliberate experimental controls. Each stripped or metadata-neutralized twin counts only once in the firmware denominator. Seven Nordic builds represent variants of one product. [Main corpus and method](reproduce.md) · [Kernel-version cohorts](versions/README.md) · [ThreadX cohort](middleware/README.md) · [Deployment cohort](field/README.md)

The inspector received the binary, and in the explicitly labeled assisted experiment a reference SDK library. Independent checks used effective configuration headers, Zephyr source declarations and linker contributions, release build settings, objdump branch targets, and paused RTOS registries or API arguments on stock QEMU. DWARF used by a validating debugger was available only to that debugger in stripped experiments. The field manifest pins upstream assets and their checksums. [Validation methods and tools](reproduce.md) · [Release manifest](field/manifest.json)

## Main matrix

Each cell shows correct facts over independently established facts. A missing field reduces recall. Every emitted family and configuration value in these scored rows was correct. The five bare-metal control images produced no family identification in any mode. A diagnostic kernel-version study exposed a family-classification omission. The table reports a full rerun after the fix and is development evidence. The holdouts below report the frozen engine separately.

| Inference target | Original ELF | DWARF removed, symbols kept | All symbols stripped | Stripped and section names neutralized |
|---|---:|---:|---:|---:|
| RTOS family | 169/169 | 169/169 | 145/169 | 143/169 |
| FreeRTOS and Zephyr configuration values | 1,641/2,008 | 1,578/2,008 | 276/2,008 | 87/2,008 |
| FreeRTOS application startup task creation sites | 191/191 | 191/191 | 90/191 | 90/191 |
| Requested initial priorities at those sites | 134/191 | 134/191 | 68/191 | 68/191 |
| FreeRTOS application startup semaphore kinds | 22/22 | 22/22 | 11/22 | 11/22 |
| Zephyr sample application static thread priorities and entries | 68/68 each | 68/68 each | 68/68 each | 0/68 |
| Zephyr sample application static semaphore initial values and limits | 6/6 each | 6/6 each | 6/6 each | 0/6 |

All 58 Zephyr and 14 RIOT images retained a family identification under ordinary stripping. Of 69 FreeRTOS images, 67 did. The corresponding outcomes were 5/6 for NuttX, 1/1 for ThreadX, 0/20 for ChibiOS and 0/1 for RT-Thread. For the ChibiOS Courbet image with names retained, six scheduler task registrations and their initial priorities were independently verified. Whole-function SDK matching agreed with the symbolized twin on 1,877/1,878 stripped function names. The exception was a compiler-specialized ChibiOS scheduler function. Kernel version, build configuration, compiler choices, and preserved section metadata all affect these measurements. [Per-family results](campaign-results.md) · [Individual predictions](results/validation.csv) · [Courbet checks](results/chibios-scheduler.json)

## Task counts and priorities

**Zephyr.** Seven Nordic Asset Tracker Template release variants supplied 65 static thread descriptors and 151 static semaphores. After symbol stripping, every descriptor, thread entry, initial priority, semaphore initial value and limit matched the original object-symbol and DWARF census, with zero extra objects. All 65 thread descriptors had priority 14. The buffer-flash Thingy:91 X image contained 11 threads and 24 semaphores in these tables. Hiding the iterable section names made all 216 descriptors unavailable. The scope is the linked static tables; dynamically created tasks and subsequent priority changes require additional evidence. [Per-image Nordic census](results/nordic-objects.json)

**FreeRTOS.** GDB observed the upstream counting-semaphore demo requesting two application tasks at priority 0 and two counting semaphores before scheduler start. A separate live-list census stopped 58 upstream builds at kernel port startup. The kernel lists contained 293 live instances. Static creation-site counts equalled live task counts in 50/58 images. The static analysis recovered 176 of 293 live name/priority pairs, with 176 of its 192 complete predictions present at the checkpoint. In the floating-point demo the four application tasks had priority 2, while the idle and timer tasks had priorities 0 and 5. A general scheduler reduction based only on the four equal application priorities would be unsound. [Creation arguments](results/init-truth.json) · [Scheduler census and limitations](census/README.md)

**ThreadX.** Fourteen of 21 attempted middleware programs built and reached first dispatch. Seven depended on test-controller facilities absent from the standalone harness. Independent walks of the kernel's created-object lists counted 48 application threads and 14 system timer threads. The original ELF supplied all 48 application name/priority pairs. After stripping, the engine identified ThreadX on all 14 from its release banner and recovered zero of the 62 live pairs. In one negative-path mutex test the binary had 14 creation sites and five registered mutexes at first dispatch. [Build failures, checks and results](middleware/README.md)

## Transfer to other kernels and products

On **32 held-out FreeRTOS builds**, the default inspector identified the kernel on 32/32 stripped images. It recovered 0/112 application task creation sites and 4/24 semaphore sites and kinds. The original named images yielded 112/112 and 24/24. A few recognizable kernel functions can establish identity even when none of the task creation APIs match the reference library.

On a further **16 FreeRTOS builds**, supplying libraries from adjacent kernel releases with generic configuration recovered 0/56 startup task sites and 2/12 semaphore kinds. Rebuilding those same adjacent SDKs with the known target board configuration recovered **56/56 sites, 12/12 semaphore kinds and 36/56 complete task name/priority pairs**, even after neutralizing section names. This was a controlled follow-up using external configuration, scored against stock QEMU observations. It measures the value of a board-matched SDK signature library. [Exact versions, commands and raw scores](versions/README.md)

The **eight blind release projects** supplied six RTOS images and two negative controls. The inspector identified FreeRTOS on IronOS and EdgeTX, and NuttX on PX4. It abstained on Crazyflie, InfiniTime, Meshtastic and both controls. None yielded workload registrations in the blind condition. On Meshtastic's separately supplied ELF with symbols retained and DWARF disabled, it recovered eight direct task sites, 20 semaphore/mutex sites and seven configuration fields. Objdump independently confirmed all eight task-call PCs. [Per-project evidence](field/README.md)

## Reproduction

To run the standalone tool, install the wheel or run `python -m pip install .`, then `firminspector inspect firmware.elf --no-dwarf -o profile.json`. To reproduce the published evaluation, start with the main campaign and then run the separately pinned holdouts. The source archive includes the per-firmware reports, truth records, per-fact scores, build-failure records, and scripts. Firmware inputs are rebuilt or fetched by digest. [Main campaign commands](reproduce.md) · [Raw primary reports](results/reports.jsonl.gz) · [Scored facts](results/facts.csv) · [SDK library regeneration](../../scripts/README.md)
