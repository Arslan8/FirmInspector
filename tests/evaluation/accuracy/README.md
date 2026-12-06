# FirmInspector 0.2 workload accuracy

On the main FreeRTOS startup benchmark, the published 0.1 engine recovered 90 of 191 task-creation sites after symbol stripping. Version 0.2 recovered **191/191 sites, 176/191 requested priorities and 22/22 semaphore kinds**. A separate execution mode recovered **645/645 initialized task records** from stripped FreeRTOS firmware on the supported Cortex-M3 port. The static and execution measurements answer different questions. A linked registration can execute multiple times, once or never. A prepared task can stay ready throughout an observation window.

The evaluations cover **464 distinct original firmware builds and release payloads**, counted by SHA-256. They comprise the original 284, 80 additional FreeRTOS builds and 101 Meshtastic radio builds, one of which already belonged to the original cohort. Different board builds and versions of a single project share code. The 80 additional FreeRTOS builds yield 66 distinct inputs after stripping and neutralizing section names. Each table below uses its own denominator and reference method.

## Static inspection

The primary comparison repeated all 696 inspections of the same 174 linked images. GNU strip removed the symbol table for the middle columns. A further condition removed custom section names while preserving mapped bytes and addresses. Stock QEMU/GDB supplied independent FreeRTOS startup observations. Zephyr declarations, linker contributions, release object symbols, and type layouts supplied independent static-object references. [Original inputs and methods](../reproduce.md) · [0.2 per-fact results](results/main-facts.csv.gz) · [0.2 per-image reports](results/main-reports.jsonl.gz)

| Primary reference facts | 0.1 stripped | 0.2 stripped | 0.2 stripped, section names neutralized |
|---|---:|---:|---:|
| RTOS families | 145/169 | 146/169 | 146/169 |
| Verified configuration values | 276/2,008 | 347/2,008 | 158/2,008 |
| FreeRTOS startup task sites | 90/191 | 191/191 | 191/191 |
| Task names at those sites | 88/191 | 189/191 | 189/191 |
| Requested initial priorities | 68/191 | 176/191 | 176/191 |
| FreeRTOS startup semaphore kinds | 11/22 | 22/22 | 22/22 |
| Zephyr sample application static thread priorities | 68/68 | 68/68 | 68/68 |

With names retained and DWARF removed, requested-priority recovery rose from 134/191 to 187/191. Across the four primary metadata conditions, 1,138 previously missing scored fields became correct. All 6,546 previously correct scored fields stayed correct. Independent objdump checks confirmed the API target of every one of 337 emitted stripped FreeRTOS task sites and 41 synchronization sites in the source-built control cohorts. The broader SDK function-name audit still had one historical ChibiOS mismatch among 2,041 stripped identifications. [Matched inputs and per-mode scores](results/main-summary.json) · [Independent validation](results/main-validation.json) · [Forwarding-only ablation](../forwarding/README.md)

**Kernel-version transfer.** Across 80 additional FreeRTOS builds, neutralized task-site recovery improved from 14/280 to **280/280**. Complete task name/priority pairs rose from 9/280 to **230/280**, and semaphore kinds from 10/60 to **35/60**. Some cohorts informed follow-up changes. In the final 24 builds held out through that tuning, the corresponding 0.2 results were 84/84 sites, 69/84 complete pairs and 5/18 semaphore kinds. On the historical four-tag holdout, 0.2 recovered 84/112 task sites, up from 0/112. The remaining 28 came from the unoptimized V11.0.0 and V11.0.1 binaries, where allocation is outlined into a helper. The shipped constructor evidence did not identify the public wrapper in these binaries. [Per-tag measurements, intermediate stages and 357-image function check](constructors.md) · [Historical holdout rerun](results/historical-holdout.json.gz)

**Zephyr without section names.** A unique, complete, structurally valid output section can identify a linked table. On seven Nordic Asset Tracker variants this recovered **65/65 static thread entries and priorities and 151/151 semaphore counts and limits** after neutralizing custom section names, up from zero with those names erased. There were zero extra objects. The evidence records the source of the table bounds. Arbitrary runs of similar bytes inside unstructured flash do not establish a complete table. [Nordic census](results/zephyr-nordic.json.gz)

**Other RTOSes.** On five symbolized production PX4/NuttX Cortex-M7 ELFs, GNU objdump independently verified 39/39 reported task sites and 315/315 semaphore or mutex sites. Stripping left no recognized constructors on these five images. The packaged Arm application-profile NuttX image is outside the Cortex-M decoder. On the 14-program ThreadX holdout, the static pass recovered all 48 live application name/priority pairs with symbols retained and zero after stripping. [NuttX ABI evaluation](../nuttx/README.md) · [ThreadX rerun](results/threadx.json.gz)

## Deployment images

Eight independently labeled product payloads were retested. RTOS identification rose from 3/6 to **6/6**; both negative controls remained unclassified. For the stripped Meshtastic RAK4631 release, the scanner recovered all eight direct task registration sites and their requested priorities. Crazyflie, IronOS, InfiniTime, PX4 and EdgeTX still yielded zero workload registrations from their blind payloads. They lacked identifiable creation APIs or a proven equivalent constructor in the enabled models. These results are a retest on known cases. [Per-product evidence](results/field-products.json) · [Assets and historical results](../field/README.md)

We also scored **every** nRF52840 board ELF in two published Meshtastic release archives. The 2.7 RAK4631 image informed development. Version 2.8.3 was scored after freezing the constructor and call-discovery behavior. Each archive's SHA-256 was checked. The analyzer saw only the stripped ELF. An independent GNU objdump run on its named twin enumerated direct calls and tail calls to public task-creation APIs. The comparison required both the same instruction address and destination address.

| Meshtastic release | Board builds | 0.1 verified task sites | 0.2 verified task sites | 0.2 extra sites |
|---|---:|---:|---:|---:|
| 2.7.26 | 44 | 0/345 | 345/345 | 0 |
| 2.8.3 | 57 | 0/503 | 503/503 | 0 |

All 101 stripped image hashes were distinct. This measurement covers static direct call sites in one product family. It does not independently validate priorities or live task counts across these boards. Neither version reported semaphore registrations in this radio experiment. [0.1 per-board reference and predictions](results/radio-releases-0.1.json.gz) · [0.2 per-board reference and predictions](results/radio-releases-0.2.json.gz)

## Observing actual tasks

The new observer inspects a code pointer stored in the initial exception frame, validates its owning control block and scheduler-list membership, then separately checks the PC, stack, task identity and Thread mode after a real restore. This lets it distinguish multiple instances of the same entry function and a callback executed within an existing task. A separate symbolized QEMU process provided ground truth for each stripped run, including the task entry actually passed at initialization and the kernel's task lists.

Across 122 FreeRTOS Cortex-M3 runs, **645/645 startup tuples** matched on control block, entry PC, name and priority. **614** of these entries were observed running, with zero extra startup records or confirmed entries. Of 122 runs, 91 reached the requested 64 restore boundaries; 31 timed out with partial observations. Every run yielded its startup snapshot. These figures describe the tested MPS2-AN385 port, TCB layouts and time windows. There is no lifetime task-count or whole-mission claim. [Observer, callback control, raw measurements and commands](../dispatch/README.md)

## Reproduce

Install the package under test in a separate Python environment. Build or fetch the release-pinned corpus with the [main reproduction guide](../reproduce.md), then run its campaign, scoring, symbol validation, Nordic census and archive commands. Use its same corpus selection and all four modes. The [constructor study](constructors.md), [forwarding ablation](../forwarding/README.md), [dispatch study](../dispatch/README.md) and [NuttX study](../nuttx/README.md) give their own exact commands. The 0.1 comparison uses commit `629a74d85805d5bb41c4e85c0ad93ea3d2541ad6`.

Run the following from the source root with GNU Arm binutils on PATH. The last command uses the same scoring code and release bytes with the original inspector on PYTHONPATH. WORK must be an external scratch directory.

```sh
mkdir -p "$WORK/radios"
for tag in 2.7.26.54e0d8d 2.8.3.65961e2; do
  archive="debug-elfs-nrf52840-$tag.zip"
  curl -fLsS "https://github.com/meshtastic/firmware/releases/download/v$tag/$archive" -o "$WORK/radios/$archive"
done
python tests/evaluation/accuracy/radio_releases.py "$WORK"/radios/*.zip --jobs 6 --output "$WORK/radio-new.json.gz"
git worktree add --detach "$WORK/inspector-0.1" 629a74d85805d5bb41c4e85c0ad93ea3d2541ad6
PYTHONPATH="$WORK/inspector-0.1/src" python tests/evaluation/accuracy/radio_releases.py \
  "$WORK"/radios/*.zip --jobs 6 --output "$WORK/radio-old.json.gz"
```
