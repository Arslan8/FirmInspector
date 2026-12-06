# Recovering arguments through direct calls

This ablation keeps FirmInspector's published RTOS and API identifications fixed. The target is the requested priority at each distinct application task-registration site actually executed before scheduler start. Stock QEMU and GDB observed 191 sites across 63 firmware builds. Baseline predictions, unchanged SDK matches, and debugger observations come from the archived main campaign. The updated analysis only receives the binary, RTOS family, and those original code matches. Per-input SHA-256 checks guard the comparison. The main updated campaign also measures changes to API identification.

| Correct / 191 | Baseline | With caller analysis | Incorrect values |
|---|---:|---:|---:|
| Requested priority, symbols retained, DWARF removed | 134 | 187 | 0 in either run |
| Requested priority, symbols stripped | 68 | 82 | 0 in either run |
| Task name, symbols retained, DWARF removed | 189 | 189 | 0 in either run |
| Task name, symbols stripped | 88 | 88 | 0 in either run |

The PollQ and integer wrappers both receive priority 2 from their callers. Registers and unescaped stack slots carry that input into the constructor. Each recovered field names the direct call PCs in the site's `direct_caller_evidence`. This scopes the value to the identified direct callers. Differing caller values, address-taken wrapper pointers in the image, firmware entry points, unknown frame aliases and unresolved contexts can withhold values. Computed indirect targets and later priority changes remain outside this inference.

Rebuild the inputs and inventory with the [primary campaign instructions](../reproduce.md), then run from the FirmInspector checkout with its Python dependencies and Arm GNU binutils.

```sh
python tests/evaluation/forwarding/evaluate.py "$WORK/campaign/inventory.json" /tmp/forwarding-sites.csv
```

[Archived per-site outcomes](sites.csv)
