# NuttX workload-registration validation

The evaluation uses five PX4 FMUv6C release/build variants plus the separate FastDyn NuttX demo from the original six-image NuttX cohort. Each original ELF is selected by its recorded SHA-256. The inspector sees a linked ELF with DWARF disabled, then an independently produced GNU strip-all copy. This exercise validates the declared direct registration APIs and the recorded sites. A call site can execute zero, one or several times. These are static results without a PX4 vehicle execution.

| Group | Inputs | Correct task sites | Correct semaphore/mutex sites | Reported extras |
|---|---:|---:|---:|---:|
| Named Cortex-M7 PX4 ELFs, DWARF disabled | 5 | 39/39 | 315/315 | 0 |
| Same Cortex-M7 PX4 ELFs, strip-all | 5 | 0/39 | 0/315 | 0 |
| Named NuttX Cortex-A-profile demo, unsupported instruction set | 1 | 0/47 | 0/55 | 0 |
| Same NuttX demo, strip-all | 1 | 0/47 | 0/55 | 0 |

The independent reference uses GNU nm to locate the declared API entry addresses and GNU objdump to enumerate immediate BL/tail-B instructions to those addresses, excluding calls inside those same API bodies. Identity requires an identical call-site PC and destination address. The supported semaphore/mutex result includes 263 semaphore initializers and 52 mutex initializers. This does not determine whether a semaphore was used as binary or counting by the application. Indirect calls, inlined constructors and API variants outside the declared adapter are outside the numerator and denominator.

Across the 39 supported named-image task sites, FirmInspector reported 34 entry addresses and two explicit requested priorities. On FMUv6C v1.13.3, independent GNU disassembly of the high- and low-priority work queue starters and GDB's actual DWARF prototype verified the first four NuttX kthread arguments. The register immediate, linked entry literal and name string agreed for both registrations: hpwork with priority 249 and entry work_hpthread, lpwork with priority 50 and entry work_lpthread. Pthread attributes and wrapper-computed priorities can remain unknown. The scored address agreement for all 39 direct calls concerns the registration API's target; the representative argument check independently covers those two complete entry/name/priority tuples.

After stripping, all five PX4 images still identified NuttX but supplied no identified creation routine. The sixth independent image has ARMv7 application-profile ELF attributes, which the Cortex-M workload adapter rejects. Its externally listed 47 and 55 static sites are supplied to make the architecture coverage gap visible.

Starting from the [pinned campaign checkout](../reproduce.md), install FirmInspector, ARM GNU binutils and Python-enabled gdb-multiarch. Run from the project root.

```sh
python tests/evaluation/nuttx/verify.py --fastdyn "$FASTDYN" --output nuttx-workload.json
```

The [six-image results](results.json) carry hashes, per-mode status, every task prediction, extra and missing site addresses, typed argument evidence and counts. The original firmware is distributed by the referenced FastDyn corpus.
