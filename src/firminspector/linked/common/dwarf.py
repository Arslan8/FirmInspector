"""Optional DWARF debug information, read as untrusted hints.

The RTOS stage never requires debug information and never takes a fact from
it. When the input (or its symbol companion) has ``.debug_info``, this module
reads it once, eagerly and defensively, into plain tuples:

- concrete subprograms with their address ranges, to cross-check the symbol
  table (a disagreement marks the debug information stale and disables every
  other use);
- call sites with constant argument values (``DW_AT_call_value`` and the GNU
  DWARF 4 forms), which can only make the stage *drop* a binary-proven fact
  that disagrees (``call_value_disagreements``), and which the receipt lists
  where the binary proved nothing (``unproven``).

Reading rules: a linked image's DWARF is already relocated, so
``--emit-relocs`` relocations in ``.rel.debug_*`` are not re-applied (their
``R_ARM_NONE`` entries from collected sections would fail). Collected
functions keep tombstone addresses (0, -1, -2): a subprogram counts only when
its range is non-empty, inside an executable load segment and not at 0, and a
call site only when its address lies in its enclosing valid subprogram. Units
of other DWARF versions, skeleton or split units, and units that fail to
parse are skipped and recorded. Any other failure leaves the information
unloaded. ``PLO_NO_DWARF=1`` disables it (for A/B runs).
"""
from dataclasses import dataclass, field
import os
import time

ENV_DISABLE = "PLO_NO_DWARF"
MAX_DEBUG_INFO_BYTES = 64 << 20
TIME_LIMIT_SECONDS = 60.0
_TOMBSTONES = (0, 0xffffffff, 0xfffffffe)
_CALL_SITES = ("DW_TAG_call_site", "DW_TAG_GNU_call_site")
_PARAMETERS = ("DW_TAG_call_site_parameter", "DW_TAG_GNU_call_site_parameter")
_SCOPES = ("DW_TAG_lexical_block", "DW_TAG_inlined_subroutine")


@dataclass(frozen=True)
class CallSite:
    return_pc: int | None
    call_pc: int | None
    tail: bool
    has_target: bool
    # Argument key ("r0".."r3" or "[sp+N]") -> (value mod 2**32, from DW_OP_addr)
    values: tuple


@dataclass
class DebugInfo:
    loaded: bool
    reason: str | None = None
    source: str | None = None
    versions: tuple = ()
    units: int = 0
    skipped_units: list = field(default_factory=list)
    subprograms: tuple = ()   # (low, high, name) per valid concrete range
    call_sites: tuple = ()
    stale: str | None = None
    check: dict = field(default_factory=dict)
    disagreements: list = field(default_factory=list)
    compared: set = field(default_factory=set)   # (pc, argument) pairs the guard compared
    _by_return: dict = field(default_factory=dict)
    _by_call: dict = field(default_factory=dict)

    @property
    def usable(self):
        """Loaded and consistent with the symbol table."""
        return self.loaded and self.stale is None

    def sites_at(self, pc, size):
        """Call-site records for the transfer at ``pc`` of ``size`` bytes (by return or call address)."""
        if not self.usable:
            return ()
        return (*self._by_return.get(pc + size, ()), *self._by_call.get(pc, ()))

    def constants_at(self, pc, size):
        """Every constant DWARF claims for an argument of the transfer at ``pc``: key -> set of values."""
        claims = {}
        for site in self.sites_at(pc, size):
            for key, value, address in site.values:
                claims.setdefault(key, set()).add((value, address))
        return claims

    def report(self):
        result = {"loaded": self.loaded, "usable": self.usable, "reason": self.reason or self.stale,
                  "source": self.source}
        if self.loaded:
            result.update(versions=list(self.versions), units=self.units, skipped_units=self.skipped_units[:20],
                          subprograms=len(self.subprograms), call_sites=len(self.call_sites),
                          call_sites_with_constants=sum(bool(site.values) for site in self.call_sites),
                          symbol_check=self.check)
        if self.usable:
            result["call_value_guard"] = {"compared": len(self.compared), "disagreed": len(self.disagreements)}
        if self.disagreements:
            result["call_value_disagreements"] = self.disagreements
        return result


def _executable(loads):
    return [(seg["p_vaddr"], seg["p_vaddr"] + seg["p_filesz"]) for seg in loads if seg["p_flags"] & 1]


def _constant(parser, attribute):
    """``(value mod 2**32, is_address)`` of a single-constant DWARF expression, or None."""
    if attribute is None or attribute.form not in ("DW_FORM_exprloc", "DW_FORM_block", "DW_FORM_block1",
                                                   "DW_FORM_block2", "DW_FORM_block4"):
        return None
    ops = parser.parse_expr(attribute.value)
    if ops and ops[-1].op_name == "DW_OP_stack_value":
        ops = ops[:-1]
    if len(ops) != 1:
        return None
    op = ops[0]
    name = op.op_name
    if name.startswith("DW_OP_lit") and name[9:].isdigit():
        return int(name[9:]), False
    if name in ("DW_OP_const1u", "DW_OP_const1s", "DW_OP_const2u", "DW_OP_const2s", "DW_OP_const4u",
                "DW_OP_const4s", "DW_OP_const8u", "DW_OP_const8s", "DW_OP_constu", "DW_OP_consts"):
        return op.args[0] & 0xffffffff, False
    if name == "DW_OP_addr":
        return op.args[0] & 0xffffffff, True
    return None


def _argument(parser, attribute):
    """The AAPCS argument a call-site parameter location names ("r0".."r3", "[sp+N]"), or None."""
    if attribute is None or attribute.form != "DW_FORM_exprloc":
        return None
    ops = parser.parse_expr(attribute.value)
    if len(ops) != 1:
        return None
    name = ops[0].op_name
    if name in ("DW_OP_reg0", "DW_OP_reg1", "DW_OP_reg2", "DW_OP_reg3"):
        return f"r{name[9:]}"
    if name == "DW_OP_breg13" and ops[0].args[0] >= 0 and ops[0].args[0] % 4 == 0:
        return f"[sp+{ops[0].args[0]}]"
    return None


def _name(die, hops=8):
    seen = set()
    while die is not None and hops and die.offset not in seen:
        seen.add(die.offset)
        attribute = die.attributes.get("DW_AT_name")
        if attribute is not None:
            value = attribute.value
            return value.decode(errors="replace") if isinstance(value, bytes) else str(value)
        ref = die.attributes.get("DW_AT_abstract_origin") or die.attributes.get("DW_AT_specification")
        if ref is None:
            return None
        die, hops = die.get_DIE_from_attribute(ref.name), hops - 1
    return None


def _ranges(dwarf, cu, die, cu_base):
    """[(low, high)] of a DIE with code ranges; [] for none; None when unsupported."""
    low = die.attributes.get("DW_AT_low_pc")
    high = die.attributes.get("DW_AT_high_pc")
    if low is not None and high is not None:
        start = low.value
        end = high.value if high.form in ("DW_FORM_addr", "DW_FORM_addrx") else start + high.value
        return [(start & ~1, end & ~1)]
    ranges = die.attributes.get("DW_AT_ranges")
    if ranges is None:
        return []
    if ranges.form != "DW_FORM_sec_offset":
        return None
    lists = dwarf.range_lists()
    if lists is None:
        return None
    base, result = cu_base, []
    for entry in lists.get_range_list_at_offset(ranges.value, cu=cu):
        if hasattr(entry, "base_address"):
            base = entry.base_address
            continue
        offset = 0 if entry.is_absolute else base
        result.append(((offset + entry.begin_offset) & ~1, (offset + entry.end_offset) & ~1))
    return result


def _read(path, loads):
    from elftools.elf.elffile import ELFFile
    from elftools.dwarf.dwarf_expr import DWARFExprParser

    with open(path, "rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name(".debug_info")
        if section is None:
            return DebugInfo(False, "no_debug_info", str(path))
        if section["sh_size"] > MAX_DEBUG_INFO_BYTES:
            return DebugInfo(False, f"debug_info_larger_than_{MAX_DEBUG_INFO_BYTES}", str(path))
        if any(name.startswith(".dwo") or name.endswith(".dwo") for name in (s.name for s in elf.iter_sections())):
            return DebugInfo(False, "split_dwarf", str(path))
        dwarf = elf.get_dwarf_info(relocate_dwarf_sections=False)
        parser = DWARFExprParser(dwarf.structs)
        code = _executable(loads)

        def in_code(start, end):
            return start not in _TOMBSTONES and start < end and any(
                lo <= start and end <= hi for lo, hi in code)

        info = DebugInfo(True, None, str(path))
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        subprograms, sites, versions = [], [], set()
        for cu in dwarf.iter_CUs():
            info.units += 1
            version = cu.header.version
            unit_type = getattr(cu.header, "unit_type", None)
            if version not in (4, 5) or unit_type in ("DW_UT_skeleton", "DW_UT_split_compile", "DW_UT_type",
                                                       "DW_UT_split_type"):
                info.skipped_units.append({"offset": cu.cu_offset, "version": version, "unit_type": unit_type})
                continue
            if time.monotonic() > deadline:
                return DebugInfo(False, "time_limit", str(path))
            try:
                top = cu.get_top_DIE()
                low = top.attributes.get("DW_AT_low_pc")
                cu_base = low.value if low is not None else 0
                unit_subprograms, unit_sites = [], []

                def visit(die, enclosing, depth):
                    if depth > 64:
                        raise ValueError("nesting too deep")
                    for child in die.iter_children():
                        tag = child.tag
                        if tag == "DW_TAG_subprogram":
                            spans = _ranges(dwarf, cu, child, cu_base)
                            valid = [span for span in spans or () if in_code(*span)]
                            if spans and valid and len(valid) == len(spans):
                                name = _name(child)
                                unit_subprograms.extend((lo, hi, name) for lo, hi in valid)
                                visit(child, tuple(valid), depth + 1)
                            # Collected, abstract or unsupported: its children describe no code.
                        elif tag in _CALL_SITES:
                            if enclosing:
                                site = _call_site(parser, child, enclosing)
                                if site is not None:
                                    unit_sites.append(site)
                        elif tag in _SCOPES or tag == "DW_TAG_namespace":
                            visit(child, enclosing, depth + 1)

                visit(top, (), 0)
            except Exception as error:  # a unit that does not parse adds nothing
                info.skipped_units.append({"offset": cu.cu_offset, "version": version,
                                           "error": f"{type(error).__name__}: {error}"[:200]})
                continue
            versions.add(version)
            subprograms.extend(unit_subprograms)
            sites.extend(unit_sites)
        info.versions = tuple(sorted(versions))
        info.subprograms = tuple(sorted(subprograms))
        info.call_sites = tuple(sites)
        for site in sites:
            if site.return_pc is not None:
                info._by_return.setdefault(site.return_pc, []).append(site)
            if site.call_pc is not None:
                info._by_call.setdefault(site.call_pc, []).append(site)
        return info


def _call_site(parser, die, enclosing):
    attributes = die.attributes

    def first(*names):
        return next((attributes[name] for name in names if name in attributes), None)

    returned = first("DW_AT_call_return_pc", "DW_AT_low_pc")
    called = first("DW_AT_call_pc")
    return_pc = returned.value & ~1 if returned is not None else None
    call_pc = called.value & ~1 if called is not None else None
    # Each address must lie in the record's own valid function (a return
    # address may equal its end after a final call); a collected function's
    # zeroed addresses never do.
    if return_pc is not None and not any(lo < return_pc <= hi for lo, hi in enclosing):
        return_pc = None
    if call_pc is not None and not any(lo <= call_pc < hi for lo, hi in enclosing):
        call_pc = None
    if return_pc is None and call_pc is None:
        return None
    values = []
    for child in die.iter_children():
        if child.tag not in _PARAMETERS:
            continue
        key = _argument(parser, child.attributes.get("DW_AT_location"))
        constant = _constant(parser, child.attributes.get("DW_AT_call_value")
                             or child.attributes.get("DW_AT_GNU_call_site_value"))
        if key is not None and constant is not None:
            values.append((key, *constant))
    tail = "DW_AT_call_tail_call" in attributes or "DW_AT_GNU_tail_call" in attributes
    target = "DW_AT_call_target" in attributes or "DW_AT_GNU_call_site_target" in attributes
    return CallSite(return_pc, call_pc, tail, target, tuple(values))


def _symbol_check(info, image):
    """Compare valid subprograms with sized Thumb function symbols at the same address."""
    sized = {}
    for name, rows in image.symbols.items():
        for address, size, kind in rows:
            if kind == "STT_FUNC" and address & 1 and size:
                sized.setdefault(address & ~1, set()).add((size, name))
    starts = {}
    for low, high, name in info.subprograms:
        starts.setdefault(low, set()).add(high - low)
    mismatched = []
    for low, sizes in sorted(starts.items()):
        symbol = sized.get(low)
        if symbol is None:
            continue
        if not sizes & {size for size, _ in symbol}:
            mismatched.append({"address": hex(low), "symbol_sizes": sorted(size for size, _ in symbol),
                               "dwarf_sizes": sorted(sizes), "symbol": sorted(name for _, name in symbol)[0]})
    without = sorted(min(name for _, name in rows) for address, rows in sized.items() if address not in starts)
    info.check = {"compared": sum(1 for low in starts if low in sized), "mismatched": mismatched[:20],
                  "mismatches": len(mismatched), "symbols_without_dwarf": len(without),
                  "symbols_without_dwarf_sample": without[:12]}
    if mismatched:
        info.stale = "subprogram_symbol_mismatch"


def debug_info(image):
    """The image's DebugInfo, read once and cached on the image (never raises)."""
    cached = getattr(image, "_debug_info", None)
    if cached is not None:
        return cached
    path = getattr(image, "symbol_path", None) or getattr(image, "path", None)
    if not getattr(image, "use_dwarf", True):
        info = DebugInfo(False, "disabled_by_inspection")
    elif os.environ.get(ENV_DISABLE) == "1":
        info = DebugInfo(False, "disabled_by_environment")
    elif getattr(image, "debug_info_stale", None):
        info = DebugInfo(False, image.debug_info_stale)
    elif path is None:
        info = DebugInfo(False, "no_input_path")
    else:
        try:
            info = _read(path, image.loads)
        except Exception as error:
            info = DebugInfo(False, f"unreadable: {type(error).__name__}: {error}"[:200], str(path))
        if info.loaded:
            try:
                _symbol_check(info, image)
            except Exception as error:
                info.stale = f"symbol_check_failed: {type(error).__name__}"[:200]
    try:
        image._debug_info = info
    except AttributeError:
        pass
    return info


def _agrees(binary, claim):
    """Whether a binary-proven word is the value DWARF claims.

    GCC writes a narrow argument's call value in the DWARF stack's generic
    type, so ``(uint16_t)0xffff`` is claimed as -1 while the caller passes
    0x0000ffff, zero-extended as the AAPCS requires. A word that is the
    zero or sign extension of its low byte or halfword therefore agrees with
    a claim that has the same low byte or halfword. Accepting more agreement
    only keeps a fact the binary proved.
    """
    value, address = claim
    binary &= 0xffffffff
    value &= 0xffffffff
    if binary == value or (address and binary & ~1 == value & ~1):
        return True
    for bits in (8, 16):
        mask = (1 << bits) - 1
        low = binary & mask
        extended = (low, (low | ~mask) & 0xffffffff if low >> (bits - 1) else low)
        if binary in extended and value & mask == low:
            return True
    return False


def guard_call_values(image, pc, size, values):
    """``values`` without the argument facts that the image's DWARF contradicts at ``pc`` (refuse-only).

    A constant ``DW_AT_call_value`` that differs from a binary-proven word
    means either the analysis or the compiler's debug information is wrong.
    The stage then drops that fact, which can only withhold a specialization,
    and records the disagreement in the receipt.
    """
    info = debug_info(image)
    if not info.usable or not values:
        return values
    claims = info.constants_at(pc, size)
    if not claims:
        return values
    kept = dict(values)
    for key, claimed in claims.items():
        if key in kept:
            info.compared.add((pc, key))
        if key in kept and not all(_agrees(kept[key], claim) for claim in claimed):
            row = {"site": hex(pc), "argument": key, "binary": hex(kept[key] & 0xffffffff),
                   "dwarf": sorted(hex(value) for value, _ in claimed)}
            if row not in info.disagreements:
                info.disagreements.append(row)
            del kept[key]
    return kept


def unproven(image, calls):
    """Service calls where DWARF claims a constant argument the binary did not prove (diagnostic).

    ``calls`` maps a call PC to ``(size, proven keys, row)``; each result row
    extends ``row`` with the arguments and their claimed values.
    """
    info = debug_info(image)
    if not info.usable:
        return []
    result = []
    for pc, (size, proven, row) in sorted(calls.items()):
        claims = info.constants_at(pc, size)
        missing = {key: sorted(hex(value) for value, _ in values) for key, values in claims.items()
                   if key not in proven and len(values) == 1}
        if missing:
            result.append({**row, "dwarf_only": missing})
    return result


def classify_transfers(image, transfers):
    """Count admitted register transfers by what DWARF says about them (diagnostic)."""
    info = debug_info(image)
    if not info.usable:
        return None
    counts = {"dwarf_tail_call": 0, "dwarf_indirect_call": 0, "none": 0}
    for pc, size in transfers:
        sites = info.sites_at(pc, size)
        if any(site.tail for site in sites):
            counts["dwarf_tail_call"] += 1
        elif sites:
            counts["dwarf_indirect_call"] += 1
        else:
            counts["none"] += 1
    return counts
