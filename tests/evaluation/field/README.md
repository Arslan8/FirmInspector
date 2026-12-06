# Blind release-firmware evaluation

FirmInspector identified **3 of 6 RTOS product releases (50%)** from deployment bytes with DWARF and symbols unavailable. It returned unknown on the other three. It assigned a family to neither of the two independent scheduler/main-loop controls. These eight projects contributed no signatures to this test.

| Upstream product and build | Independently established family | Blind result | Deciding or insufficient evidence |
| --- | --- | --- | --- |
| Crazyflie 2, 2026.08 | FreeRTOS | Unknown | One distinct SDK routine |
| IronOS TS100, v2.23 | FreeRTOS | FreeRTOS | Three distinct SDK routines |
| PineTime InfiniTime, 1.16.1 | FreeRTOS | Unknown | One distinct SDK routine |
| PX4 FMUv5, v1.18.0 | NuttX | NuttX | Resident NuttShell banner |
| EdgeTX Pocket, v2.12.6 | FreeRTOS | FreeRTOS | Three distinct SDK routines |
| Meshtastic RAK4631, v2.7.26.54e0d8d | FreeRTOS | Unknown | Two distinct SDK routines |
| Betaflight STM32F405, 2026.12.1 | Project's cooperative scheduler | Unknown | No qualifying family evidence |
| FreeJoy, v1.7.3b0 | Application main loop | Unknown | No qualifying family evidence |

The positive-label precision was 3/3. The small convenience sample spans flight controllers, a watch, a soldering iron, a radio transmitter, a mesh node and a joystick controller. Its mix of five FreeRTOS positives and one NuttX positive constrains any cross-family conclusion. An unknown result on a negative control records an abstention. The program does not identify bare metal.

The default stripped-code rule for identifying a family from bundled SDK code requires three distinct matches. IronOS and EdgeTX cleared that threshold. Changes in kernel versions, build configuration and linked machine code can break these exact signatures. The measured one- and two-match cases establish insufficient evidence in these particular binaries. The evaluation did not isolate which build change caused each missing signature.

**Workload coverage was weaker than family identification.** None of the eight blind images yielded any task or semaphore registration records. Their runtime counts remain unknown. On Meshtastic's separately supplied ELF with symbols and DWARF disabled, the same engine found FreeRTOS, eight direct task creation sites, 20 semaphore/mutex creation sites and seven configuration fields. GNU objdump independently located the exact same eight direct task-call PCs. These are static call sites, which include kernel code and can execute multiple times. The field trial did not enumerate runtime objects or independently validate every inferred configuration value.

The eight Meshtastic callers requested priorities 0 once, 1 once, 2 twice, 3 three times and 10 once. At PC 0x4bec8, the InputBroker constructor passes 10 on the stack. The image also yielded a maximum-priority-count inference of 5. The raw caller argument is reproducible even when it exceeds the configured range. Effective runtime priority requires the port's range handling and execution evidence. This same-ELF symbol-retention control contributes no extra product to the denominator.

## Reproduce

Install FirmInspector and Arm GNU binutils, then run from the package root.

```sh
python -m pip install .
python tests/evaluation/field/evaluate.py --work /tmp/firminspector-releases --output /tmp/field-results.json
```

The checked-in results record the SHA-256 of the frozen Python sources, signature packs and linked catalogs. The manifest pins download checksums, zip members, releases and ground-truth sources. The release assets stay in the external working directory. All eight assets were retrieved successfully for the recorded run. The script supplies only an anonymous ELF and disables DWARF for every invocation. The analyzer receives no project name, expected family, source tree, upstream configuration or custom signature pack.

The raw/HEX products ship without ELF section metadata. GNU binutils wraps the deployed bytes in anonymous executable flash sections. Each contiguous Intel HEX range gets its own section, preserving gaps. The script validates the Thumb reset vector and every wrapped flash address and byte. The PX4 envelope is decompressed and checked against its declared size. The PineTime image uses the MCUBoot header length and documented slot address. EdgeTX publishes a combined boot/application image. Treating the flash as candidate code supplies no symbols, RAM layout or original function boundaries. For Meshtastic, GNU objcopy strips the producer ELF while preserving its allocated section bytes and addresses. A second run uses the supplied symbol table for comparison.

The controls use the selected builds' own scheduler or main loop, as documented in the version-matched source. For Meshtastic, the board's release configuration selects the nRF52 Arduino core, whose startup creates a FreeRTOS task and starts the scheduler. The published unstripped binary independently contains linked implementations of `vTaskStartScheduler`, `vTaskSwitchContext` and `xTaskCreate`. Only the blind variant contributes to family recall.
