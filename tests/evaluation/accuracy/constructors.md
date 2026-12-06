# FreeRTOS constructor identification on stripped Cortex-M firmware

Stock FirmInspector identified FreeRTOS on every build in this experiment, yet often missed the addresses of the creation functions. On the Cortex-M3 `PollQ` GCC -O2 example, the independent SDK's `xTaskCreate` uses 80 bytes for the task control block and stores an ownership byte at offset 77. The target uses 92 and 87. The function's stable instructions, registers, control flow and call relationships agree. Its old whole-function hash differs.

FirmInspector now recompiles an upstream SDK under synthetic configurations and identifies which instruction operands vary with structure layout. A library pattern can parameterize immediate moves and fixed offsets in non-SP, non-PC loads and stores when varying the task-name length changed those operands in otherwise identical reference machine code. The matcher retains register choices, instruction widths, other operand bits, and control flow. It checks at least 256 invariant bits per function. Every masked call has to decode as a direct Thumb BL into executable memory, and repeated and distinct call targets have to agree with the reference. A short literal anchor selects possible locations before verification. Conflicting or duplicated identities remain unknown. Reports identify this evidence as `sdk_layout_signature`.

Separately compiled queue-set and trace configurations cover constructors whose generated control flow changes. The earlier kernel library covers implementations that inline queue initialization. Only upstream kernel objects supply these libraries. The target firmware, its configuration, its debug information and its symbols are unavailable to the matcher during stripped inference. Inlining a constructor into its callers can still remove the whole reference body. This matcher supports candidate identification for subsequent site and ABI checks.

## Transfer to previously unevaluated kernel releases

All 80 images were linked and executed on stock QEMU. They exercise four upstream applications (integer, semtest, recmutex and BlockQ) on MPS2 Cortex-M3 at GCC 13.2.1 -O0 and -O2. GNU strip and section-name neutralization preserve the allocated bytes and addresses. A separate GDB execution of the named twin recorded distinct application creation sites reached before scheduler start. Each fraction counts per-image sites and repeated source sites across builds. Priorities are requested initial priorities.

| Cohort | Stage | Task sites | Complete task name and priority | Semaphore site and kind |
|---|---|---:|---:|---:|
| 32 builds, V10.2.1, V10.4.3, V10.6.1, V11.3.0 | Published baseline | 14/112 | 9/112 | 4/24 |
| Same 32 | Initial task libraries and caller analysis | 112/112 | 92/112 | 4/24 |
| Same 32 | Plus queue-set/trace configurations | 112/112 | 92/112 | 14/24 |
| Same 32 | Plus pre-10.2 queue SDK | 112/112 | 92/112 | 20/24 |
| 24 builds, V10.2.0, V10.3.0, V10.4.2 | Published baseline | 0/84 | 0/84 | 3/18 |
| Same 24 | First exposure, after queue-set/trace additions | 84/84 | 69/84 | 3/18 |
| Same 24 | Plus pre-10.2 queue SDK | 84/84 | 69/84 | 10/18 |
| 24 builds, V10.0.1, V10.3.1-kernel-only, V10.4.1-kernel-only | Published baseline | 0/84 | 0/84 | 3/18 |
| Same 24 | Final libraries, first exposure | 84/84 | 69/84 | 5/18 |

The four-tag cohort was first inspected after generating the task libraries. Its missing semaphore sites prompted the queue-set/trace study. The next three tags exposed additional differences in older queue bodies, prompting the V10.1.1 SDK library. The last three tags were held out through both changes. They show that identifying tasks transfers more consistently than identifying semaphore APIs. On each cohort the final named ELFs recovered every scored registration, name, priority and semaphore kind. A static registration does not establish task liveness.

The results retain every GDB observation and static prediction for the published revision, the intermediate experiments and the final libraries. [Four kernel tags](results/four-kernel-tags.json.gz) · [Three queue tags](results/three-queue-tags.json.gz) · [Three final tags](results/three-final-tags.json.gz)

## Identity precision

A separate audit stripped 357 distinct named ELFs, including the original 174 inputs, the prior 88 version-transfer builds, these 80 additional builds, 14 ThreadX holdout programs and the Meshtastic product ELF. All 836 emitted layout-labelled functions agreed with a function symbol at the same address in the original twin. Of these, 707 had no exact legacy match. Repeated addresses in related firmware builds remain per-image observations. Seven additional field releases lacked a named twin and do not contribute to this precision denominator. [Exact per-function outcomes](results/constructor-identities.json.gz)

## Reproduce

Use the toolchain and source checkouts in the [main build procedure](../reproduce.md). Install the checked-out FirmInspector in the Python environment. The standalone tool ships the generated libraries, so normal use requires no compiler. To regenerate the three task libraries, pass the FreeRTOS-Kernel checkout at `89592801dd8b73329a7583719b7e3567b50910e5`, V10.4.6 at `a4b28e35103d699edf074dfff4835921b481b301`, or V10.6.2 at `18ed8886fe3eed9dbe433a82cdc62ce5dc0315eb`. For the queue option library use the first commit. The pre-10.2 queue library uses the official V10.1.1 tree, `d6c89bb3a078bd51a830d30a22919a952bdc424c`.

```sh
python scripts/build_layout_signatures.py "$KERNEL" -o layout.json
python scripts/build_layout_signatures.py "$KERNEL" --queue-options -o queue.json
python scripts/build_layout_signatures.py "$KERNEL_V1011/FreeRTOS/Source" --queue-options -o queue-v10.1.1.json
for cohort in accuracy queue legacy-queue; do
  python tests/evaluation/versions/build.py "$WORK/$cohort" "$FREERTOS" "$FASTDYN" "--$cohort-holdout"
  python tests/evaluation/versions/evaluate.py "$WORK/$cohort" --gdb "$GDB" --output "$WORK/$cohort.json"
done
python tests/evaluation/accuracy/verify_constructors.py --inventory "$WORK/campaign/inventory.json" \
  --versions "$WORK/versions" "$WORK/holdout" "$WORK/transfer" "$WORK/accuracy" \
  "$WORK/queue" "$WORK/legacy-queue" --threadx "$THREADX_BUILD" --field "$FIELD_BUILD" \
  --output "$WORK/constructor-identities.json"
```

To reproduce the baseline, use the same built ELFs and scoring script, with FirmInspector at `629a74d85805d5bb41c4e85c0ad93ea3d2541ad6` on PYTHONPATH. The first task stage used the three task libraries with no supplementary queue-option pack. The intermediate queue stage added `freertos-queues-cm3.json`. The final stage also uses `freertos-queues-v10.1.1.json`. [Version-study prerequisites](../versions/README.md) · [Field assets](../field/README.md) · [ThreadX build](../middleware/README.md)
