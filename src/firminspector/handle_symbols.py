"""Name the storage receiving a confirmed constructor result, independently of use resolution."""
from collections import defaultdict
from functools import lru_cache

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A
from elftools.common.exceptions import DWARFError, ELFError
from elftools.dwarf.callframe import FDE
from elftools.dwarf.dwarf_expr import DWARFExprParser

from .debug import _name
from .linked.common.dwarf import _ranges


def _global_names(elf, image, addresses):
    names = defaultdict(set)
    wanted = addresses & image.isolated_data_words
    if wanted:
        for section in (".symtab", ".dynsym"):
            symbols = elf.get_section_by_name(section)
            if symbols is None:
                continue
            for sym in symbols.iter_symbols():
                addr = sym["st_value"]
                if (addr in wanted and sym["st_info"]["type"] == "STT_OBJECT"
                        and isinstance(sym["st_shndx"], int) and sym["st_size"] == 4 and sym.name):
                    names[addr].add(sym.name)
    return {addr: next(iter(options)) for addr, options in names.items() if len(options) == 1}


def _single_op(parser, attribute):
    if attribute and attribute.form == "DW_FORM_exprloc":
        ops = parser.parse_expr(attribute.value)
        if len(ops) == 1:
            return ops[0]


def _layout(variable):
    die = variable
    seen = set()
    while "DW_AT_type" in die.attributes and die.offset not in seen:
        seen.add(die.offset)
        die = die.get_DIE_from_attribute("DW_AT_type")
        if die.tag == "DW_TAG_pointer_type":
            size = die.attributes.get("DW_AT_byte_size")
            return size.value if size else die.cu["address_size"], True
        if die.tag not in {"DW_TAG_typedef", "DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type"}:
            size = die.attributes.get("DW_AT_byte_size")
            return size.value if size else None, False
    return None, False


def _decl_location(dwarf, die):
    attrs = die.attributes
    if "DW_AT_decl_file" not in attrs or "DW_AT_decl_line" not in attrs:
        return {}
    lines = dwarf.line_program_for_CU(die.cu)
    if lines:
        files = lines.header.file_entry
        i = attrs["DW_AT_decl_file"].value - (1 if lines["version"] < 5 else 0)
        if 0 <= i < len(files):
            return dict(decl_file=files[i].name.decode(errors="replace"), decl_line=attrs["DW_AT_decl_line"].value)
    return {}


# DWARF's ARM register numbers are distinct from Capstone register identifiers.
_FRAME_REGS = {7: A.ARM_REG_R7, 11: A.ARM_REG_R11, 13: A.ARM_REG_SP}


def _local_name(dwarf, parser, fn, pc, ins, cu_base, cfa_at):
    """Match a scoped DWARF location to the actual register + displacement at the store."""
    if ins.id != A.ARM_INS_STR or ins.writeback:
        return None
    mem = ins.operands[-1]
    if mem.type != A.ARM_OP_MEM or mem.mem.index or mem.mem.base not in _FRAME_REGS.values():
        return None
    floor = mem.mem.disp
    candidates = []
    pending = [fn]
    while pending:
        for child in pending.pop().iter_children():
            if child.tag in {"DW_TAG_lexical_block", "DW_TAG_inlined_subroutine"}:
                ranges = _ranges(dwarf, fn.cu, child, cu_base)
                if not ranges:
                    return None
                if any(lo <= pc < hi for lo, hi in ranges):
                    if child.tag == "DW_TAG_inlined_subroutine":
                        return None
                    pending.append(child)
                continue
            if child.tag not in {"DW_TAG_variable", "DW_TAG_formal_parameter"}:
                continue
            attrs = child.attributes
            if "DW_AT_location" not in attrs:
                continue
            op = _single_op(parser, attrs["DW_AT_location"])
            if op is None or "DW_AT_start_scope" in attrs:
                return None
            if (0x50 <= op.op <= 0x6f or op.op_name in {"DW_OP_regx", "DW_OP_addr"}):
                continue  # Register-only or static storage cannot be this stack word.
            if 0x70 <= op.op <= 0x8f:
                reg, displacement = op.op - 0x70, op.args[0]
            elif op.op_name == "DW_OP_fbreg":
                base = _single_op(parser, fn.attributes.get("DW_AT_frame_base"))
                if base and 0x50 <= base.op <= 0x6f:
                    reg, displacement = base.op - 0x50, op.args[0]
                elif base and base.op_name == "DW_OP_call_frame_cfa" and (rule := cfa_at(pc)):
                    reg, displacement = rule.reg, rule.offset + op.args[0]
                else:
                    return None
            else:
                return None
            if _FRAME_REGS.get(reg) != mem.mem.base:
                return None
            size, pointer = _layout(child)
            if displacement >= floor + 4:
                continue
            if size is None:
                return None
            if displacement + size > floor:
                if (displacement != floor or size != 4 or not pointer or
                        child.tag != "DW_TAG_variable" or not _name(child)):
                    return None
                candidates.append(child)
    if len(candidates) == 1:
        die = candidates[0]
        return dict(name=_name(die), scope="local", source="dwarf_frame_location",
                    function=_name(fn), **_decl_location(dwarf, die))


def _local_names(elf, image, stores):
    if not stores or not elf.has_dwarf_info(strict=True):
        return {}
    dwarf = elf.get_dwarf_info(relocate_dwarf_sections=False, follow_links=False)
    parser = DWARFExprParser(dwarf.structs)
    decoder = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
    decoder.detail = True

    @lru_cache(maxsize=1)
    def frame_entries():
        return [entry for entry in dwarf.CFI_entries() if isinstance(entry, FDE)] if dwarf.has_CFI() else []

    @lru_cache(maxsize=None)
    def cfa_at(pc):
        frames = [entry for entry in frame_entries() if
                  entry["initial_location"] <= pc < entry["initial_location"] + entry["address_range"]]
        if len(frames) == 1:
            for row in reversed(frames[0].get_decoded().table):
                if row["pc"] <= pc:
                    rule = row.get("cfa")
                    return rule if rule and rule.expr is None and isinstance(rule.offset, int) else None

    result = defaultdict(list)
    for cu in dwarf.iter_CUs():
        top = cu.get_top_DIE()
        cu_lo = top.attributes.get("DW_AT_low_pc")
        cu_base = cu_lo.value if cu_lo else 0
        ranges = _ranges(dwarf, cu, top, cu_base)
        if ranges and not any(lo <= owner < hi for lo, hi in ranges for owner in stores):
            continue
        for fn in cu.iter_DIEs():
            if fn.tag != "DW_TAG_subprogram":
                continue
            start = fn.attributes.get("DW_AT_low_pc")
            if not start or (owner := start.value & ~1) not in stores:
                continue
            ranges = _ranges(dwarf, cu, fn, cu_base)
            for pc in stores[owner]:
                if image.owner(pc) != owner or not any(lo <= pc < hi for lo, hi in ranges or ()):
                    continue
                region = image.region(pc, 2)
                if not region or not region.executable:
                    continue
                offset = pc - region.address
                ins = next(decoder.disasm(region.data[offset:offset+4], pc, 1), None)
                if ins is not None:
                    result[pc].append(_local_name(dwarf, parser, fn, pc, ins, cu_base, cfa_at))
    return {pc: rows[0] for pc, rows in result.items() if len(rows) == 1 and rows[0]}


def annotate_handle_symbols(elf, image, objects, stores, *, use_dwarf):
    """Attach names only to slots where an object handle was actually stored."""
    writers = defaultdict(set)
    for row in stores:
        if "storage" in row:
            writers[row["storage"]].add(row["object_site"])
    globals_ = _global_names(elf, image, {addr for addr, sites in writers.items() if len(sites) == 1})
    frame_stores = defaultdict(set)
    for row in stores:
        if "frame_owner" in row:
            frame_stores[row["frame_owner"]].update(row["store_sites"])
    locals_ = {}
    if use_dwarf:
        try:
            locals_ = _local_names(elf, image, frame_stores)
        except (DWARFError, ELFError, KeyError, IndexError, TypeError, ValueError):
            pass  # Optional labels require readable, unambiguous debug information.
    by_site = {obj["site"]: obj for obj in objects}
    for row in stores:
        site = row["object_site"]
        if site not in by_site:
            continue
        if row.get("storage") in globals_:
            records = [dict(name=globals_[row["storage"]], scope="global", source="elf_symbol",
                            storage=row["storage"], store_sites=row["store_sites"])]
        elif "frame_owner" in row:
            records = [dict(locals_[pc], frame_owner=row["frame_owner"], frame_offset=row["frame_offset"],
                            store_sites=[pc]) for pc in row["store_sites"] if pc in locals_]
        else:
            continue
        if records:
            obj = by_site[site]
            obj.setdefault("handle_symbol_evidence", []).extend(records)
            obj["handle_symbols"] = sorted({r["name"] for r in obj["handle_symbol_evidence"]})
