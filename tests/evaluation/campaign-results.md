# FirmInspector emulator-firmware evaluation

**On the 174-image development and retest corpus, FirmInspector identified 145 of 169 RTOS-bearing images after full symbol stripping (85.8%).** It abstained on 24 and assigned no wrong RTOS family. Five independently labeled bare-metal controls produced five abstentions. RTOS identification transferred better than detailed configuration recovery. Only **276 of 2,008 reference configuration values (13.7%)** survived ordinary stripping. The same linked images were tested in each condition. [Raw report archive](results/reports.jsonl.gz) · [Per-fact scores](results/facts.csv)

| Correct / checked | Original ELF | Symbols, DWARF removed | Strip-all | Strip-all, section names neutralized |
|---|---:|---:|---:|---:|
| RTOS family, seven families | 169/169 | 169/169 | 145/169 | 143/169 |
| FreeRTOS configuration values | 464/693 | 401/693 | 276/693 | 87/693 |
| Zephyr configuration values | 1,177/1,315 | 1,177/1,315 | 0/1,315 | 0/1,315 |
| FreeRTOS startup task creation sites | 191/191 | 191/191 | 90/191 | 90/191 |
| Task names at those sites | 189/191 | 189/191 | 88/191 | 88/191 |
| Task initial priorities at those sites | 134/191 | 134/191 | 68/191 | 68/191 |
| FreeRTOS application startup semaphore kinds | 22/22 | 22/22 | 11/22 | 11/22 |
| Zephyr sample application static thread priorities and entries | 68/68 each | 68/68 each | 68/68 each | 0/68 |
| Zephyr sample application static semaphore counts and limits | 6/6 each | 6/6 each | 6/6 each | 0/6 |

Missing fields count against recall. Every emitted value in this table matched its applicable independent truth. Whole-function signature names have a separate error rate. The scope of static table records, runtime observations and reference configurations differs, so these rows have independent denominators.

| RTOS family | Images | Correct after strip-all | Correct with neutralized section names |
|---|---:|---:|---:|
| FreeRTOS | 69 | 67 | 65 |
| Zephyr | 58 | 58 | 58 |
| ChibiOS | 20 | 0 | 0 |
| RIOT | 14 | 14 | 14 |
| NuttX | 6 | 5 | 5 |
| ThreadX | 1 | 1 | 1 |
| RT-Thread | 1 | 0 | 0 |

The corpus includes 26 distinct FreeRTOS Common/Minimal application modules, each built twice, and 25 Zephyr sample applications, each built on two boards. There are also six changed-configuration FreeRTOS builds, five Trebuchet applications, 23 ChibiOS and RIOT demos, 15 flight build variants, 11 vendor release images, seven packaged RTOS demos, and five bare-metal ports. The 96 family/application labels include repeated projects and closely related ports. They should not be interpreted as 96 independent commercial products. The separate deployed payload and kernel-version cohorts have their own denominators. [Corpus manifest](results/corpus.json) · [Build and scoring method](reproduce.md)

## What strength reduction can use

On seven Nordic Asset Tracker Template 1.6.1 release configurations **every linked static thread descriptor had initial priority 14**. Individual images contained 7–11 such descriptors. The buffer-flash Thingy:91 X image had **11 static threads and 24 static semaphores**. The stripped outputs correctly identified all 65 static threads, including entry points and priorities, and all 151 static semaphores, including initial counts and limits, with zero extra descriptors across the seven builds. The ELF linker preserved the names and shape of its iterable sections after strip-all. An independent oracle counted individual object symbols that tiled each linker-bounded table and read fields using the original DWARF layout. Neutralizing section names made all these object counts unavailable. Runtime thread creation, automatic kernel threads and later priority changes require separate analysis before specializing a scheduler. [Product census and per-image priority distributions](results/nordic-objects.json)

The upstream FreeRTOS counting-semaphore demo requested two application tasks at priority zero and two counting semaphores before starting the scheduler. The FreeRTOS evaluation covered 63 such startup traces and independently checked source ownership, branch targets and ABI arguments with GDB on stock QEMU. The engine explicitly reports unknown runtime totals. A site inside a loop can create several objects, and a later code path can create others. The field-level results quantify how often the static inspector recovered the arguments at actual startup sites. [GDB observations](results/init-truth.json)

Across the Zephyr sample suite, independent application-source initializers verified 68 thread and six semaphore declarations. Counting every linker input contribution, including kernel/driver objects, yielded 68 static threads and 14 semaphores. The stripped result recovered every one and introduced zero extras. For FreeRTOS, an independent disassembly check of all 152 emitted stripped task callsites and 11 emitted semaphore callsites in the source-built control cohorts verified their target API. These scopes include static callsites that the pre-scheduler trace did not take. [Source declarations](results/zephyr-truth.json) · [Link-map and disassembly checks](results/validation.json)

## Why results differ

Stripping removes the linker-exported absolute Kconfig values used by Zephyr configuration inference. Named iterable sections can still expose static task and semaphore descriptors, even on an image that has lost its configuration constants. Compiled SDK reference matches recover a subset of FreeRTOS routine identities. The argument interpreter returns unknown when it cannot establish a priority at a creation site. A compiler can specialize, inline, or rename functions, producing different machine code across versions and RTOS configurations. The ChibiOS stripped images show the present reference coverage is insufficient.

One stripped SDK match had the wrong function name. A ChibiOS CMSIS demo's symbolized twin identifies the function at 0x08000730 as `__sch_ready_behind.isra.0`. FirmInspector matched `chSchReadyI` at that address. The other 1,877 stripped matches agreed exactly with symbols in the original input. This is a concrete limitation of machine-code fingerprinting. It is one reason an optimizer should separately verify the ABI and semantic preconditions of a rewrite. [Individual match outcomes](results/validation.csv)

The first four-pack pass identified 141/169 stripped and 100/169 neutralized images. After inspecting the evidence, the family rule accepted three distinct code matches from the same trusted SDK. Repeating the full 696-run campaign on the same images gave the table above. All 11 Nordic/Flipper linked vendor releases passed family identification in both stripped conditions on retest. This selection and rerun constitute development evidence. The separate field and version tests measure different deployments and release builds. [First-pass results](results/first-pass/summary.json) · [Retest results](results/summary.json)
