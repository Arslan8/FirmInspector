# FreeRTOS kernel-version transfer

We built four upstream FreeRTOS workloads at GCC 13.2.1 -O0 and -O2 across eleven kernel tags. The application modules are integer, semtest, recmutex and BlockQ. All 88 linked images reached the pre-scheduler boundary on stock QEMU. GDB separately observed creation arguments. Scores use distinct application call sites executed before scheduler start. Each image and mode has its own digest and per-site outcomes in the JSON results.

| Cohort | Images | RTOS family in neutralized ELF | Task sites in neutralized ELF | Semaphore kinds in neutralized ELF |
|---|---:|---:|---:|---:|
| Five diagnostic tags, initial rule | 40 | 20/40 | 28/140 | 5/30 |
| Same five tags, revised rule | 40 | 40/40 | 28/140 | 5/30 |
| Four subsequent held-out tags | 32 | 32/32 | 0/112 | 4/24 |
| Two further transfer tags, bundled libraries | 16 | 16/16 | 0/56 | 2/12 |
| Same 16, extra adjacent releases with the generic SDK configuration | 16 | 16/16 | 0/56 | 2/12 |
| Same 16, extra adjacent releases with the known board configuration | 16 | 16/16 | 56/56 | 12/12 |

All six neutralized rows used zero target DWARF and zero target symbols. The board configuration in the last row is external information. We tested it after seeing the generic-library result. It establishes the effect of compiling the reference SDKs with the board configuration on these images. With that information, 36/56 sites also supplied the correct complete task name and priority pair. The symbolized versions of the same 16 images produced the same 36/56 complete pairs.

The diagnostic tags were V10.4.6, V10.5.1, V10.6.2, V11.1.0 and V11.2.0. These exposed a classifier omission. Recognized SDK functions could be missing from the shorter symbol-anchor list. The revised rule accepts three distinct function addresses recognized by one bundled kernel library. We then evaluated V10.4.5, V10.5.0, V11.0.0 and V11.0.1. The final transfer targets were V10.4.4 and V10.6.0. The optional adjacent reference kernels were V10.4.6 and V10.6.2, independently compiled from source. None of the libraries used application code, symbols, addresses or bytes from the test ELFs.

After preparing the dependencies and pinned application sources in the main reproduction guide, run the commands below from the FirmInspector root. Set FREERTOS to the FreeRTOS umbrella checkout and FASTDYN to the FastDyn checkout.

```sh
python tests/evaluation/versions/build.py "$WORK/versions" "$FREERTOS" "$FASTDYN"
python tests/evaluation/versions/evaluate.py "$WORK/versions" --output "$WORK/versions.json"
python tests/evaluation/versions/build.py "$WORK/holdout" "$FREERTOS" "$FASTDYN" --holdout
python tests/evaluation/versions/evaluate.py "$WORK/holdout" --output "$WORK/holdout.json"
python tests/evaluation/versions/build.py "$WORK/transfer" "$FREERTOS" "$FASTDYN" --transfer
for v in V10.4.6 V10.6.2; do
    python scripts/build_signatures.py "$WORK/versions/$v/kernel" -o "$WORK/$v.json"
    python scripts/build_signatures.py "$WORK/versions/$v/kernel" \
      --config "$WORK/transfer/V10.4.4/FreeRTOSConfig.h" -o "$WORK/$v-board.json"
done
python tests/evaluation/versions/evaluate.py "$WORK/transfer" --output "$WORK/transfer.json" \
    --signatures "$WORK/V10.4.6.json" --signatures "$WORK/V10.6.2.json"
python tests/evaluation/versions/evaluate.py "$WORK/transfer" --output "$WORK/transfer-board.json" \
    --signatures "$WORK/V10.4.6-board.json" --signatures "$WORK/V10.6.2-board.json"
```

The evidence is in `tests/evaluation/results/{cross-versions,holdout-versions,transfer-versions,transfer-known-config}.json`. The initial diagnostic is in `tests/evaluation/results/development/cross-versions-before.json`. The transfer experiment uses the published FastDyn MPS2 board configuration with its unused trace-recorder include removed.
