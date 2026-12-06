# Rebuild the bundled kernel signatures

FirmInspector uses short byte anchors followed by a hash over a whole function with its relocation fields masked. The scripts read relocatable kernel objects with pyelftools. Building the libraries is optional when installing the release wheel. GCC version, optimization flags and kernel configuration affect which signatures match. Each JSON library records its upstream source commit and the matched functions. The FreeRTOS reference includes GCC -O0, -Os and -O2 builds.

Use Arm GNU GCC 13.2.1 and the source checkouts and dependencies in the [campaign build procedure](../tests/evaluation/reproduce.md). Install FirmInspector in the Python environment that runs the scripts. Set WORK to the campaign directory. For Zephyr, put the campaign's CMake and west tool environment on PATH. The make-based RIOT and ChibiOS steps write their object files to the respective SDK checkouts. Use separate reference checkouts for independent application builds.

```sh
mkdir -p "$WORK/reference-packs"
python scripts/build_signatures.py "$WORK/FreeRTOS/FreeRTOS/Source" \
    -o "$WORK/reference-packs/freertos-cm3.json"
PATH="$WORK/z-env/bin:$PATH" "$WORK/inspection-env/bin/python" scripts/build_zephyr_signatures.py \
    "$WORK/zephyr" "$WORK/zephyr-reference" --cmsis "$WORK/modules/hal/cmsis" \
    -o "$WORK/reference-packs/zephyr-cm3.json"
python scripts/build_other_signatures.py RIOT "$WORK/RIOT" -o "$WORK/reference-packs/riot-cm4.json"
python scripts/build_other_signatures.py ChibiOS "$WORK/ChibiOS" -o "$WORK/reference-packs/chibios-cm3.json"
```

| Reference library | Source commit | Functions or compiler-specific variants |
|---|---|---:|
| FreeRTOS-Kernel | `89592801dd8b73329a7583719b7e3567b50910e5` | 195 |
| Zephyr | `36940db938a8f4a1e919496793ed439850a221c2` | 112 |
| RIOT | `1a418ccfedeb79dbce1d79f49e63a28906184794` | 19 |
| ChibiOS | `88b84600b59d2f39c9d9137aacdc9f098b374b4a` | 43 |

For optional FreeRTOS libraries built with a supplied board configuration, pass `--config path/to/FreeRTOSConfig.h`. The script records the supplied header's digest. [Controlled configuration experiment](../tests/evaluation/versions/README.md)

The FreeRTOS constructor libraries add whole-function fingerprints that allow SDK-dependent structure layout operands. The reference headers, kernel commits and rebuild commands are in [constructor recovery](../tests/evaluation/accuracy/constructors.md).
