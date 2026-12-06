# Task argument recovery in FirmInspector 0.2.1

FirmInspector recovered all 617 reference workload fields in the 63 DWARF-bearing FreeRTOS builds. These comprise a site, name and requested priority for each of 191 task registrations and a site and kind for each of 22 semaphore registrations. The independent FreeRTOS reference recorded application calls before scheduler startup on stock QEMU. All 222 application declaration fields in the 18 scored DWARF-bearing Zephyr builds also agreed. Those fields cover the site, entry and priority of 68 static threads and the site, initial count and limit of six static semaphores. [Main evaluation design](../reproduce.md)

| FreeRTOS input | Fully recovered builds in 0.2.0 | Fully recovered builds in 0.2.1 | Names in 0.2.1 | Requested priorities in 0.2.1 |
|---|---:|---:|---:|---:|
| Original with DWARF | 59/63 | **63/63** | 191/191 | 191/191 |
| Symbol table retained, DWARF removed | 59/63 | 62/63 | 189/191 | 191/191 |
| Symbol table and DWARF stripped | 51/63 | 54/63 | 189/191 | 180/191 |
| Stripped and section names neutralized | 51/63 | 54/63 | 189/191 | 180/191 |

The four missing priorities occurred in IntSemTest, MessageBufferDemo and StreamBufferInterrupt. Each caller writes the priority to an outgoing stack slot and then stores a word to a separate linked scalar. When the stack frame stays private and the destination and extent of the global object are known, that store preserves the stack argument. The compiler's DWARF call-site entries for these four calls only described the register arguments. The machine instructions supplied all four priority values.

The two missing names occurred in AbortDelay. The unoptimized caller loads the string address through an initialized private pointer in RAM. The additional analysis uses DWARF to identify a file-local pointer in a supported GNU C compilation unit, checks its linked storage, examines how its address is used, and follows the value from a verified load to the call argument. The task row records the pointer slot, initializer, audited load addresses and assumptions under `name_evidence`. Disabling DWARF disables this inference. A read through a mutable global can still return unknown.

The pointer analysis is restricted to the checked Cortex-M GNU C code-generation pattern, with ordinary C object access, the linked initial RAM contents, and no external writers to the object. It requires the dedicated data section, literal-address references, and an initializer pointing into read-only string data. In particular, firmware using a different startup copy or a DMA writer needs a separate argument for the pointer's value. The stack analysis assumes valid, separately allocated ABI stack storage. Site arguments describe creation requests. Runtime multiplicity, failed registrations, varying arguments at the same site and subsequent priority changes have separate semantics.

We rebuilt four modified versions of the real AbortDelay firmware. A direct write, a write through an escaped address, byte writes and a conditional update each changed the first task's name. GDB observed the replacement in all four. The static inspector withheld the modified name and recovered the unaffected second name in all four. [Observed calls and predictions](results/dataflow-name-changes.json)

Across all 696 primary inspections, the comparison paired 12,084 scored fields using the original image, input hash, metadata mode and field. Eighteen missing values became correct. Every previously correct field remained correct. Separately, on 168 FreeRTOS kernel-version builds the original DWARF-bearing images reproduced all 588 observed application task sites with their names and priorities and all 126 semaphore sites with their kinds. These are related builds of four workloads across kernel versions. [Primary results and per-site changes](results/dataflow-workloads.json)

## Reproduce

Install the tested revision, build the pinned corpus, and collect the independent debugger observations as described in the [main reproduction guide](../reproduce.md). Run the primary campaign and scorer with the same input selection. The `complete_workloads` field in the score summary groups only images with reference workload fields, by RTOS, metadata mode and presence of .debug_info. The archived 0.2.0 comparison uses commit `783b051c1abd001a9471a2b6b36c7fdfafeedef1`.

```sh
python tests/evaluation/campaign.py --work "$WORK" --fastdyn "$FASTDYN" --treb "$TREB" \
    --reference-corpus tests/evaluation/results/corpus.json --out "$WORK/dataflow" --jobs 8
python tests/evaluation/score.py --campaign "$WORK/dataflow" --work "$WORK" --freertos "$FREERTOS" \
    --out "$WORK/dataflow-scores"
python tests/evaluation/verify_predictions.py "$WORK/dataflow" "$WORK/dataflow-scores"
python tests/evaluation/accuracy/mutable_names.py "$WORK" "$FREERTOS" "$FASTDYN" "$WORK/name-changes"
python -m pytest -q
```

The [kernel-version](../versions/README.md) and [additional kernel-tag](constructors.md) instructions build the six version cohorts. Run `python tests/evaluation/versions/evaluate.py BUILD_DIRECTORY --output cohort.json` for each and use the `original` rows. Each run executes the matching firmware with GDB on stock QEMU and inspects the original and stripped images separately.
