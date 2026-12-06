"""Orchestrate one inspection and bind every fact to the exact image."""
import hashlib
from io import BytesIO
from importlib.resources import files
from pathlib import Path

from elftools.elf.elffile import ELFFile

from . import __version__
from .configuration import infer
from .debug import inspect_debug
from .families import identify
from .image import Image
from .signatures import recover
from .workload import analyze_stream
from .workload_zephyr import storage_declarations
from .zephyr_objects import inspect_tables


def inspect(elf_path, *, use_dwarf=True, signature_packs=()):
    data = Path(elf_path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    with BytesIO(data) as stream:
        elf = ELFFile(stream)
        if elf["e_type"] not in {"ET_EXEC","ET_DYN"}:
            raise ValueError("inspection requires a linked ELF executable or shared image")
        im = Image(elf)
        if not im.exec_sections:
            raise ValueError("no allocated executable sections in this ELF")
        debug, debug_status = inspect_debug(im, use_dwarf)
        pack_dir = files("firminspector").joinpath("data")
        bundled = sorted((p for p in pack_dir.iterdir() if p.name.endswith(".json")), key=lambda p: p.name)
        matches = recover(im, [*bundled, *signature_packs], bundled=bundled)
        rtos = identify(im, matches)
        family = rtos["family"]
        config = infer(im, family, debug)
        declared, declarations = {}, []
        if family == "Zephyr":
            declared, coverage = inspect_tables(im)
            sems = declared["semaphores"]
            for sem in sems:
                declarations.append(dict(site=sem["site"], storage_address=sem["object"], kind=sem["kind"],
                                         family="semaphore", name=sem["name"], origin="static_descriptor",
                                         evidence=sem["table_evidence"], caller_pc=None, storage_arg=None,
                                         handle_source="argument",
                                         attributes={"initial_count": sem["initial_count"], "limit": sem["limit"]}))
            known = {r["storage_address"] for r in declarations}
            if use_dwarf and im.machine == "EM_ARM" and elf.elfclass == 32 and elf.little_endian:
                declarations.extend(r for r in storage_declarations(im) if r["storage_address"] not in known)
        workload = analyze_stream(BytesIO(data), im.fn, family, use_dwarf=use_dwarf,
                                  tick_bits=config.get("tick_width_bits", {}).get("value"),
                                  declared_tasks=declared.get("tasks", ()), declared_objects=declarations)
        if family == "Zephyr":
            workload["static_tables"] = coverage
            for category, rows in declared.items():
                workload[category].extend(rows)
        priorities = [row.get("priority") for row in workload["tasks"]]
        workload["known_initial_priority_site_counts"] = {str(p): priorities.count(p) for p in sorted(set(priorities) - {None})}
        workload["unknown_initial_priority_sites"] = priorities.count(None)
        workload["observed_same_initial_priority"] = (
            len(set(priorities)) == 1 if len(priorities) >= 2 and None not in priorities else None)
        return {"schema_version": 1, "tool": "FirmInspector", "tool_version": __version__,
                "input": {"sha256": digest, "machine": im.machine, "elf_class":elf.elfclass,
                          "endianness":im.order}, "debug":debug_status,
                "signature_matches":matches, "rtos":rtos, "configuration":config,
                "workload":workload, "fact_scope":"linked-image static evidence",
                "optimizer_contract":"Candidate selection only. Require independent ABI and rewrite-specific proofs."}
