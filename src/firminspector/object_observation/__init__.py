"""Bounded, symbol-assisted execution of a FreeRTOS workload on MPS2-AN385."""
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm
from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .. import __version__
from ..guest_probe import run_probe
from ..runtime_observation import _config
from ..thumb_sites import Image
from ..workload_apis import CREATORS, OPERATIONS
from .trace import summarize


def _bind(elf, image):
    table = elf.get_section_by_name(".symtab")
    if table is None or not elf.has_dwarf_info(strict=True):
        raise ValueError("requires linked function symbols and FreeRTOS task DWARF")
    names = set(CREATORS) | set(OPERATIONS) | {"vTaskDelete"}
    by_name, by_pc = {}, {}
    for symbol in table.iter_symbols():
        if symbol["st_info"]["type"] != "STT_FUNC" or not isinstance(symbol["st_shndx"], int):
            continue
        pc = symbol["st_value"] & ~1
        by_pc.setdefault(pc, set()).add(symbol.name)
        if symbol.name in names:
            by_name.setdefault(symbol.name, set()).add(pc)
    hooks, ambiguous = {}, []
    for api, addresses in sorted(by_name.items()):
        pc = min(addresses)
        # Merged functions cannot reveal which of their aliases was invoked
        # from the entry PC. Retain that gap in the coverage receipt.
        if len(addresses) != 1 or len(by_pc[pc]) != 1 or not image.code(pc):
            ambiguous.append(api)
            continue
        spec = CREATORS.get(api) or OPERATIONS.get(api)
        item = dict(api=api, words=spec.word_count if spec else 1)
        if spec and spec.family == "task_notification":
            if "index" in spec.parameter_args:
                item["notification_index_arg"] = spec.parameter_args["index"]
            elif "Generic" not in api:
                item["notification_index"] = 0
        hooks[pc] = item
    if not any(b["api"] in CREATORS or b["api"] in OPERATIONS for b in hooks.values()):
        raise ValueError("no separately identifiable supported object API")
    return hooks, ambiguous


def observe_workload(elf_path, *, qemu="qemu-system-arm", gdb="gdb-multiarch", max_events=128, timeout=20.0):
    """Observe API entries and normal returns in one bounded single-vCPU execution."""
    if type(max_events) is not int or not 1 <= max_events <= 100000:
        raise ValueError("max_events must be between 1 and 100000")
    if not math.isfinite(timeout) or not 0 < timeout <= 3600:
        raise ValueError("timeout must be positive and at most 3600 seconds")
    with tempfile.TemporaryDirectory(prefix="fi-workload-") as temp:
        work = Path(temp)
        path = work / "firmware.elf"
        shutil.copyfile(elf_path, path)
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        report = dict(schema_version=1, tool="FirmInspector", tool_version=__version__,
                      mode="observed_workload", input_sha256=sha, machine="mps2-an385", cpu="cortex-m3",
                      max_events=max_events, timeout_seconds=timeout, scope="executed linked API entries and matched "
                      "normal returns in this window; unexecuted, inlined and unrecognized operations are outside coverage",
                      objects=[], operations=[], edges=[])
        try:
            cfg = _config(path)
            with path.open("rb") as stream:
                elf, image = ELFFile(stream), Image(stream, {})
                hooks, ambiguous = _bind(elf, image)
        except (ValueError, ELFError) as error:
            return dict(report, status="unsupported", detail=str(error))
        if not shutil.which(qemu) or not shutil.which(gdb):
            return dict(report, status="observation_error", detail="requires stock qemu-system-arm and Python-enabled GDB")
        installed = sorted(x["api"] for x in hooks.values())
        report["coverage"] = dict(instrumented=installed, ambiguous=ambiguous,
                                  absent_symbols=sorted((set(CREATORS) | set(OPERATIONS)) - set(installed) - set(ambiguous)),
                                  task_context="current TCB and typed name/priority in Thread mode after first SVC",
                                  object_identity="non-null constructor return and observed deletion or subsequent allocation")
        trace = work / "events.jsonl"
        cfg.update(hooks=hooks, trace=str(trace), max_events=max_events)
        result = run_probe(path, work, qemu, gdb, timeout, cfg, Path(__file__).with_name("gdb_probe.py"), symbols=True)
        decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        decoder.detail = True

        def site(entry):
            pc = (entry["lr"] & ~1) - 4
            region = image.region(pc, 4)
            if region and image.code(pc):
                raw = region.data[pc-region.address:pc-region.address+4]
                ins = next(decoder.disasm(raw, pc, count=1), None)
                if ins and ins.size == 4 and ins.id == arm.ARM_INS_BL and ins.operands[0].imm & 0xffffffff == entry["pc"]:
                    return pc
            return None

        events = []
        if trace.exists():
            with trace.open("rb") as stream:
                for line in stream:
                    if line.endswith(b"\n"):
                        events.append(json.loads(line))
                    elif result.get("status") != "partial_timeout":
                        result.update(status="observation_error", detail="incomplete debugger trace record")
        report.update(result)
        report.update(summarize(events, site))
        if report["status"] == "completed_window" and report["api_entries"] != max_events:
            report.update(status="observation_error", detail="recorded event count differs from the completed window")
        for call in (*report["creations"], *report["operations"]):
            pc = call["site"]
            call["caller"] = image.functions.get(image.owner(pc)) if pc is not None else None
        return report
