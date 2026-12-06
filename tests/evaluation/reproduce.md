# Reproducing the four-mode firmware campaign

The published cohort contains 174 distinct input file hashes and 96 labels formed from the RTOS family and application name. The latter groups many board builds, optimization levels, releases and controlled Kconfig changes, but also includes individual demo ports. It is not a count of independent products. The main vendor-release cohort comprises seven firmware variants of Nordic Asset Tracker Template 1.6.1 and four Flipper 1.5.1 releases across two firmware roles. Five bare-metal controls are ports of one interrupt-server application. The independent kernel-version and deployed-payload experiments have their own methods.

Use Linux, Python 3.12, Arm GNU embedded GCC 13.2.1, Arm GNU binutils, GNU Make, QEMU 8.2.2, GDB multiarch 15.1, CMake 3.31, Ninja, devicetree compiler 1.7.0, and working newlib nano multilib. Install FirmInspector and its declared requirements in its own Python environment. Use a separate venv for the original Zephyr v3.7 build tools to preserve its Python compatibility. The historical build retained all dependencies and large firmware files outside the project.

```sh
# Run from the standalone FirmInspector source root.
set -eu
I=$PWD
WORK=/tmp/firminspector-corpus
mkdir -p "$WORK/modules/hal"
clone_at() {
  dest=$1
  if ! test -d "$dest/.git"; then git init -q "$dest"; fi
  git -C "$dest" fetch --depth=1 "$2" "$3"
  git -C "$dest" checkout --detach FETCH_HEAD
}
clone_at "$WORK/FreeRTOS" https://github.com/FreeRTOS/FreeRTOS.git 48d4714c71da903b39baa4615b623525a0c0e2a3
git -C "$WORK/FreeRTOS" submodule update --init --depth 1 FreeRTOS/Source
clone_at "$WORK/RIOT" https://github.com/RIOT-OS/RIOT.git 1a418ccfedeb79dbce1d79f49e63a28906184794
clone_at "$WORK/ChibiOS" https://github.com/ArduPilot/ChibiOS.git 88b84600b59d2f39c9d9137aacdc9f098b374b4a
clone_at "$WORK/zephyr" https://github.com/zephyrproject-rtos/zephyr.git 36940db938a8f4a1e919496793ed439850a221c2
clone_at "$WORK/modules/hal/cmsis" https://github.com/zephyrproject-rtos/cmsis.git 4b96cbb174678dcd3ca86e11e1f24bc5f8726da0
clone_at "$WORK/modules/hal/ti" https://github.com/zephyrproject-rtos/hal_ti.git b85f86e51fc4d47c4c383d320d64d52d4d371ae4
clone_at "$WORK/FastDyn" https://github.com/boardrunner2049/FastDyn.git 4851a81596b1fde32023a6c447a2c994a770c3e8
F=$WORK/FastDyn
python3 -m venv "$WORK/inspection-env"
"$WORK/inspection-env/bin/pip" install "$I"
PY=$WORK/inspection-env/bin/python
python3 -m venv "$WORK/z-env"
"$WORK/z-env/bin/pip" install 'cmake==3.31.10' 'west==1.5.0' 'pyelftools==0.29' -r "$WORK/zephyr/scripts/requirements-base.txt"
PATH="$WORK/z-env/bin:$PATH" python tests/evaluation/build_zephyr.py "$WORK"
python3 tests/evaluation/build_examples.py "$WORK"
python3 tests/evaluation/build_freertos.py "$WORK" "$WORK/FreeRTOS" "$F"
python3 tests/evaluation/products/fetch.py "$WORK/products"
```

Build the five Trebuchet firmware inputs using FastDyn's pinned firmware fixture. These commands require FastDyn's normal build environment. An existing corpus from the six-stage campaign can be passed directly as `FRAMES`.

```sh
FRAMES=$WORK/frames
(
  cd "$F"
  export TREBUCHET_WORK="$FRAMES"
  tools/trebuchet/trebuchet.sh fixture firmware
  for w in compute libbench fwbench kernbench algobench; do
    TREBUCHET_WORKLOAD="$w" tools/trebuchet/trebuchet.sh fixture build
  done
)
python3 tests/evaluation/init_oracle.py "$WORK" --treb "$FRAMES" --output "$WORK/init-truth.json"
python3 tests/evaluation/zephyr_truth.py "$WORK" "$WORK/zephyr-truth.json"
"$PY" tests/evaluation/campaign.py --work "$WORK" --fastdyn "$F" --treb "$FRAMES" \
  --reference-corpus tests/evaluation/results/corpus.json --out "$WORK/campaign" --jobs 12
"$PY" tests/evaluation/score.py --campaign "$WORK/campaign" --work "$WORK" \
  --freertos "$WORK/FreeRTOS" --out "$WORK/scored"
"$PY" tests/evaluation/verify_predictions.py "$WORK/campaign" "$WORK/scored"
"$PY" tests/evaluation/nordic_objects.py "$WORK/campaign" "$WORK/scored/nordic-objects.json"
python3 tests/evaluation/archive.py "$WORK/campaign" "$WORK/scored/reports.jsonl.gz"
```

The build manifest records failures as well as successes. The primary sample suite attempted 62 Zephyr builds (31 apps on two Cortex-M3 boards), 58 FreeRTOS builds (26 upstream modules at two compiler settings plus six configuration controls), and 27 RIOT/ChibiOS demos. All 58 FreeRTOS builds succeeded. Fifty Zephyr and 23 RIOT/ChibiOS builds succeeded. Excluded Zephyr combinations encountered newlib header discovery, logging-dictionary DWARF-tool incompatibility or missing gperf for userspace. Excluded RIOT/ChibiOS examples encountered optional C++ or picolibc libraries, package download or board source/driver build errors. Select the released corpus by IDs to keep the denominator stable across environments. Freshly built ELF hashes can vary with GCC paths, linker output or DWARF data. All image hashes in a given campaign are captured before stripping and again after each transformation.

## Conditions and independent truth

- **Original** preserves the supplied ELF. The **symbols** condition removes DWARF using GNU strip-debug. **Stripped** uses strip-all. On this toolchain strip-all retains named allocated sections. **Neutral** additionally erases application-specific section names while preserving conventional names and all allocated payload bytes, addresses and flags. It retains ELF architecture and section boundaries; this experiment does not claim support for raw flash blobs. The inspector receives a fresh anonymous basename and output directory for every run, with no map, configuration, reference twin, external debug file or target-specific hints. Reports include input hashes. All four modes use the same default shipped reference packs.
- Independent RTOS identities come from the selected upstream projects, release records, FastDyn target profiles and packaged introspection examples. The source-matched FreeRTOS demos and Zephyr samples share kernel versions with independently compiled SDK reference objects. Reported application-level results therefore include favorable same-kernel conditions. Grouped vendor and held-out kernel results show how much that matters.
- FreeRTOS task and semaphore truth uses stock QEMU with GDB breakpoints on allocator-independent RTOS creation APIs from reset until entry to `vTaskStartScheduler`. The oracle records each ABI argument, validates the direct branch target independently with objdump, and identifies application callers with addr2line. Each repeated callsite counts once per field. These are actually executed pre-scheduler creation requests. The oracle excludes unexecuted and later sites from recall and supplies no upper bound on lifetime or concurrency. A separate objdump check validates the API target named by every emitted FreeRTOS task/semaphore site in this build subset.
- Zephyr application declarations are recovered from preprocessed application translation units using their actual compile commands. Symbol addresses from the reference ELF pair them to all four test inputs. Each linked initializer is scored for presence, priority/entry or semaphore initial value/limit. A separate checker enumerates every static object from final linker **input** section contributions, including objects originating in the OS. These two scopes have different denominators.
- The vendor census uses all seven Nordic releases. It independently tiles each linker-bounded table with STT_OBJECT symbols from the original ELF, gets field offsets/widths from original DWARF, then compares those records to every analysis condition. These reference fields never go to the inference CLI.
- Configuration correctness compares a fixed set of 26 Zephyr keys against enabled numeric/boolean and explicitly disabled values in the generated Kconfig or distributed release configuration. Missing settings are unknown. FreeRTOS uses eleven predefined fields, read from the compiler's effective preprocessor definitions, including kernel defaults. Positive evidence for enabled services and absent optional APIs does not prove the converse.
- The first-pass summaries preserve the results before whole-family identification was changed to accept multiple independent SDK function matches. The 174-image rerun is a development/retest comparison. Later-held-out cohorts are reported separately. Different compiler images with the same application source are never presented as independent applications.
