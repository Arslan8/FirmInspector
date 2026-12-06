# FirmBOLT binary-analysis extraction

Current FirmBOLT checkouts already contain the FirmInspector submodule. The following instructions reproduce the original extraction with FirmInspector commit `629a74d85805d5bb41c4e85c0ad93ea3d2541ad6`.

Apply `firmbolt-7be4aa0.patch` to FirmBOLT commit `7be4aa08016479dbab3bc96687adfaab5e3eb230`. It replaces the linked-ELF workload inference, task discovery, loop and caller analysis implementations with imports from FirmInspector. Compatibility modules preserve existing internal callers. The extracted library uses Capstone and pyelftools. Its machine-evidence API can run directly on a linked firmware image or on FirmBOLT's live image view after prior passes have edited it. FirmBOLT retains instruction rewriting, pass selection, validation of edits and code generation. Its native LLVM bitcode analyses and dynamic TB profiling are distinct input workflows.

Install alongside FirmBOLT in the same virtual environment.

```sh
git -C "$FIRMBOLT" checkout 7be4aa08016479dbab3bc96687adfaab5e3eb230
git -C "$FIRMBOLT" apply "$FIRMINSPECTOR/integration/firmbolt/firmbolt-7be4aa0.patch"
python -m pip install -e "$FIRMINSPECTOR" -e "$FIRMBOLT[rtos]"
python -m pytest -q "$FIRMBOLT/tests/unit/test_firminspector_contract.py"
firminspector inspect firmware.elf --no-dwarf -o firmware.facts.json
```

An RTOS plan can bind the report with `"inspection": "firmware.facts.json"`. The input hash must exactly match the image the stage consumes, including after any earlier native rewrite. The stage saves the report digest. An unidentified or differently identified kernel can never enable a kernel-specific transformation. Unknown/ambiguous structural identities still require explicit handling. The linked selector admits each kernel's previously supported machine ABI. A fully stripped firmware may therefore yield a FirmInspector diagnostic identification but receive no binary rewriting.

With FreeRTOS, `"service_policy": {"name": "firmlooper", "task_scope": "inspected_application"}` limits selection to application roots whose creation PC **and** entry also match the live binary analysis. Missing sites remain ineligible. The existing instruction- and ABI-level checks still apply to the selected calls. An initial priority or semaphore creation-site count alone cannot prove a whole-execution scheduler invariant.

For clients needing linked service arguments and task/service membership, the public read-only entry point is `firminspector.linked.services.inspect_services(elf_path, use_dwarf=False)`. The report includes unresolved registrations and restricts coverage to its mapped direct Thumb transfers.

## Reproduce integration checks

The historical checkout materialized the exact source files used by the comparison. The preimage Git blob IDs of every edited existing file matched the pinned FirmBOLT tree. Use two independent source trees (original and patched) in the comparison. The images are the five GCC -O0 FreeRTOS applications from FastDyn's six-stage recipe and a release of the same libbench firmware compiled with GCC -O2. The inspector is installed independently.

```sh
python "$FIRMINSPECTOR/integration/firmbolt/verify_consumer.py" \
  --original "$BASELINE_FIRMBOLT/src" --patched "$FIRMBOLT/src" --inspector "$FIRMINSPECTOR/src" \
  --output comparison.json "$FRAMES"/{compute,fwbench,kernbench,libbench,algobench}/fw/O0/RTOSDemo.out \
  "$OPT_FRAMES/libbench/fw/O2/RTOSDemo.out"
python "$FIRMINSPECTOR/integration/firmbolt/verify_task_selection.py" \
  --patched "$FIRMBOLT/src" --inspector "$FIRMINSPECTOR/src" --output task-selection.json \
  --elf "$FRAMES/compute/fw/O0/RTOSDemo.out"
```

All six produced byte-identical pre/post-extraction firmware and legacy workload/candidate reports. The five -O0 guest images had zero changed instruction spans in both modes. The -O2 libbench image contained two real patched spans in each mode. The qualified compute report selected four independently verified application roots and 17 eligible calls. An invented creation address produced zero eligible calls. An obsolete digest or conflicting kernel caused a failure. The raw outcomes are in `comparison.json` and `task-selection.json`. No firmware is included.
