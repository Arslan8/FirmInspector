"""Initialized private pointers in a restricted GNU C Cortex-M address model.

A dedicated data section gives a C object independent placement. Its defining C
unit can name it directly. Other units can acquire a C pointer to it only if its
address escapes. Require literal-pool materialization and verify every such
reference is consumed by a load. This scoped evidence assumes C object
provenance, the linked initial RAM contents and no external RAM writers.
"""
from bisect import bisect_right
import struct

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A
from elftools.common.exceptions import DWARFError, ELFError

from .linked.freertos.caller_facts import _incoming_states, _it_members


def _spans(ranges):
    merged = []
    for start, end in sorted(ranges):
        if start >= end:
            raise ValueError("invalid compilation-unit address range")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _unit_ranges(info, cu, top):
    attrs = top.attributes
    low = attrs.get("DW_AT_low_pc")
    base = low.value if low else 0
    if "DW_AT_ranges" in attrs:
        result = []
        for row in info.range_lists().get_range_list_at_offset(attrs["DW_AT_ranges"].value, cu):
            if hasattr(row, "base_address"):
                base = row.base_address
            else:
                delta = 0 if row.is_absolute else base
                result.append((delta + row.begin_offset, delta + row.end_offset))
        return result
    high = attrs.get("DW_AT_high_pc")
    return [(base, high.value if high.form == "DW_FORM_addr" else base + high.value)] if low and high else []


def _source_units(elf, image, candidates):
    """Require local, file-scope pointer definitions in independently placed GNU C sections."""
    result, ambiguous = {}, set()
    if not elf.has_dwarf_info(strict=True):
        return result
    info = elf.get_dwarf_info(relocate_dwarf_sections=False, follow_links=False)
    for cu in info.iter_CUs():
        top = cu.get_top_DIE()
        producer = top.attributes.get("DW_AT_producer")
        flags = producer.value.split() if producer and isinstance(producer.value, bytes) else []
        if (flags[:1] != [b"GNU"] or not any(x.startswith(b"C") and x[1:].isdigit() for x in flags)
                or not {b"-O0", b"-fdata-sections", b"-ffunction-sections"} <= set(flags)
                or any(x.startswith((b"-fpic", b"-fPIC", b"-fpie", b"-fPIE", b"-flto")) for x in flags)):
            continue
        globals_in_unit, functions = [], []
        for child in top.iter_children():
            attrs = child.attributes
            if child.tag == "DW_TAG_subprogram":
                if attrs.get("DW_AT_declaration"):
                    continue
                if "DW_AT_ranges" in attrs or "DW_AT_low_pc" not in attrs:
                    functions = None
                    break
                start = attrs["DW_AT_low_pc"].value
                if start == 0 and not image.code(start):
                    continue  # GNU ld writes a zero low PC for a GC'd input section.
                high = attrs.get("DW_AT_high_pc")
                if not high or not image.code(start):
                    functions = None
                    break
                end = high.value if high.form == "DW_FORM_addr" else start + high.value
                functions.append((start, end))
            elif child.tag == "DW_TAG_variable" and not attrs.get("DW_AT_external"):
                loc = attrs.get("DW_AT_location")
                # DW_OP_addr on the ELF32 little-endian ports supported here.
                if not loc or loc.form != "DW_FORM_exprloc" or len(loc.value) != 5 or loc.value[0] != 3:
                    continue
                slot = int.from_bytes(loc.value[1:], "little")
                if slot not in candidates or "DW_AT_type" not in attrs:
                    continue
                typ = child.get_DIE_from_attribute("DW_AT_type")
                name = attrs.get("DW_AT_name")
                if typ.tag == "DW_TAG_pointer_type" and name and name.value == candidates[slot].encode():
                    globals_in_unit.append(slot)
        if globals_in_unit and functions:
            ranges = [(lo, hi) for lo, hi in _unit_ranges(info, cu, top) if lo or image.code(lo)]
            if _spans(functions) != _spans(ranges):
                continue
            for slot in globals_in_unit:
                if slot in result:
                    ambiguous.add(slot)
                result[slot] = functions
    return {slot: functions for slot, functions in result.items() if slot not in ambiguous}


def _literals(image, slot, functions):
    """Only initialized data containing the private address may be owned literal pools."""
    result = set()
    starts = tuple((lo, hi) for lo, hi in functions if image.code(lo))
    for region in image.regions:
        for addr in range(slot, slot + 5):
            needle = addr.to_bytes(4, "little")
            offset = region.data.find(needle)
            while offset != -1:
                pc = region.address + offset
                owner = any(lo <= pc and pc + 4 <= hi for lo, hi in starts)
                # An adjacent independent object can legitimately start at
                # one-past. Within the unit, its uses must not reconstruct the slot.
                if addr == slot + 4 and not owner and region.executable:
                    offset = region.data.find(needle, offset + 1)
                    continue
                mode = bisect_right(image.modes, pc) - 1
                if (not region.executable or not owner or pc % 4 or mode < 0
                        or image.mode[image.modes[mode]] != "$d" or addr not in (slot, slot + 4)):
                    return None
                result.add(pc)
                offset = region.data.find(needle, offset + 1)
    return result


def _code(image, decoder, start, end):
    pc = start
    while pc < end:
        index = bisect_right(image.modes, pc)
        limit = min(end, image.modes[index]) if index < len(image.modes) else end
        region = image.region(pc, limit - pc)
        if not region or index == 0:
            raise ValueError("missing code or mapping symbol")
        mode = image.mode[image.modes[index - 1]]
        if mode == "$t":
            data = region.data[pc-region.address:limit-region.address]
            for ins in decoder.disasm(data, pc):
                pc += ins.size
                yield ins
            if pc != limit:
                raise ValueError("incomplete Thumb interval")
        elif mode != "$d":
            raise ValueError("unsupported code mapping")
        pc = limit


def _read_then_dead(ins, body):
    """Require a whole-word read and no subsequent use of the address register."""
    reg = ins.operands[0].reg
    if not A.ARM_REG_R0 <= reg <= A.ARM_REG_R12:
        return False
    load = body.get(ins.address + ins.size)
    if not load or load.id != A.ARM_INS_LDR or load.writeback or load.cc != A.ARM_CC_AL:
        return False
    dst, mem = load.operands
    if (mem.type != A.ARM_OP_MEM or mem.mem.base != reg or mem.mem.index or mem.mem.disp
            or dst.reg == A.ARM_REG_PC):
        return False
    if dst.reg == reg:
        return True
    kill = body.get(load.address + load.size)
    return (kill is not None and kill.id in (A.ARM_INS_MOV, A.ARM_INS_MOVW)
            and kill.cc == A.ARM_CC_AL and kill.operands[0].reg == reg
            and kill.operands[1].type == A.ARM_OP_IMM)


def _check_accesses(image, body, slot, reads, literal_values, conditionals):
    """Veto another known address computation that reaches the object, including offsets."""
    start = min(body)
    states = _incoming_states(body, {start}, {}, conditionals, {}, literal_values,
                              immutable_word=image.word, aapcs_calls=True)
    for pc, (regs, _) in states.items():
        ins = body[pc]
        for op in ins.operands:
            if op.type != A.ARM_OP_MEM or op.mem.base not in regs:
                continue
            base = regs[op.mem.base]
            if op.mem.index:
                if op.mem.index not in regs:
                    # Indexed accesses based in the slot's RAM bank need a
                    # range proof. The declared layout has no such requirement
                    # for an ordinary access via a stack or flash base.
                    if base >> 16 == slot >> 16:
                        return False
                    continue
                if op.shift.type not in (A.ARM_SFT_INVALID, A.ARM_SFT_LSL):
                    return False
                delta = regs[op.mem.index] << op.shift.value
                base += -delta if op.subtracted else delta
            address = (base + op.mem.disp) & 0xffffffff
            # Eight conservatively covers the supported word and doubleword
            # writes. Use the actual width for narrow and ordinary accesses.
            name = ins.mnemonic.split(".")[0]
            width = (1 if name in ("strb", "ldrb", "ldrsb") else
                     2 if name in ("strh", "ldrh", "ldrsh") else
                     4 if name in ("str", "ldr") else 8)
            if address < slot + 4 and slot < address + width and pc not in reads:
                return False
    return True


def _reads(image, decoder, slot, functions, literals):
    seen, reads = set(), []
    for start, end in functions:
        if not image.code(start) or image.sizes.get(start) != end - start:
            return None
        body = {ins.address: ins for ins in _code(image, decoder, start, end)}
        if not body:
            return None
        conditional = _it_members(body)
        literal_values = {}
        for ins in body.values():
            # Refuse alternative absolute data-address materialization in this
            # unit. Allow MOVW alone for small integer data in a high RAM bank.
            if ins.id == A.ARM_INS_MOVT or (ins.id in (A.ARM_INS_MOV, A.ARM_INS_MVN)
                    and ins.operands[-1].type == A.ARM_OP_IMM
                    and (ins.operands[-1].imm & 0xffffffff) >> 16 == slot >> 16):
                return None
            for mem in (op.mem for op in ins.operands if op.type == A.ARM_OP_MEM and op.mem.base == A.ARM_REG_PC):
                address = ((ins.address + 4) & ~3) + mem.disp
                word = image.word(address)
                if ins.id == A.ARM_INS_LDR and word is not None:
                    literal_values[ins.address] = word
                # A doubleword or unaligned load can include an adjacent pool word.
                width = 8 if ins.id == A.ARM_INS_LDRD else 4
                if not any(address < lit + 4 and lit < address + width for lit in literals):
                    continue
                if (ins.id != A.ARM_INS_LDR or address not in literals or ins.writeback or mem.index
                        or ins.address in conditional or not _read_then_dead(ins, body)):
                    return None
                seen.add(address)
                if image.word(address) == slot:
                    reads.append(ins.address + ins.size)
        if not _check_accesses(image, body, slot, reads, literal_values, conditional):
            return None
    return sorted(reads) if reads and seen == literals else None


def _loaded_bytes(elf, addr, length, offset):
    """Require a single identity-mapped load supplying the exact section bytes."""
    end = addr + length
    owners = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD" and
              any(s[key] < end and addr < s[key] + s["p_memsz"] for key in ("p_paddr", "p_vaddr"))]
    if len(owners) != 1:
        return False
    seg = owners[0]
    return (seg["p_paddr"] == seg["p_vaddr"] <= addr and end <= seg["p_vaddr"] + seg["p_filesz"]
            and seg["p_offset"] + addr - seg["p_vaddr"] == offset)


def private_pointer_values(elf, image, candidates=None):
    """Return a proved initializer and its address-use evidence per reached RAM slot."""
    table = elf.get_section_by_name(".symtab")
    if table is None or not image.supported or not image.modes or candidates == set():
        return {}
    slots = {}
    symbols = list(table.iter_symbols())
    for sym in symbols:
        slot = sym["st_value"]
        if candidates is not None and slot not in candidates:
            continue
        if (slot < 65536 or slot > 0xfffffffa or slot % 4 or sym["st_size"] != 4
                or sym["st_info"]["bind"] != "STB_LOCAL" or sym["st_info"]["type"] != "STT_OBJECT"
                or not isinstance(sym["st_shndx"], int)):
            continue
        sec = elf.get_section(sym["st_shndx"])
        region = image.region(slot, 4)
        if (not region or not region.writable or region.address != slot or len(region.data) != 4
                or sec.name != ".data." + sym.name or sec["sh_addr"] != slot or sec["sh_size"] != 4):
            continue
        target, = struct.unpack("<I", region.data)
        name = image.string(target)
        if not name or not _loaded_bytes(elf, slot, 4, sec["sh_offset"]):
            continue
        # A second linked name for the storage can expose it to another unit.
        if any(other is not sym and other.name.partition(".")[0] not in ("$a", "$d", "$t") and isinstance(other["st_shndx"], int)
               and other["st_info"]["type"] in ("STT_OBJECT", "STT_NOTYPE") and
               (other["st_size"] and other["st_value"] < slot + 4 and slot < other["st_value"] + other["st_size"]
                or other["st_shndx"] == sym["st_shndx"] and slot <= other["st_value"] < slot + 4)
               for other in symbols):
            continue
        text_sections = [section for section in elf.iter_sections() if section["sh_flags"] & 2
                         and section["sh_addr"] <= target < section["sh_addr"] + section["sh_size"]]
        if len(text_sections) == 1:
            text = text_sections[0]
            length = len(name) + 1
            if (not text["sh_flags"] & 1 and target + length <= text["sh_addr"] + text["sh_size"]
                    and _loaded_bytes(elf, target, length, text["sh_offset"] + target - text["sh_addr"])):
                slots[slot] = (sym.name, target)
    if not slots:
        return {}
    result = {}
    decoder = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
    decoder.detail = True
    try:
        for slot, functions in _source_units(elf, image, {s: val[0] for s, val in slots.items()}).items():
            literals = _literals(image, slot, functions)
            reads = _reads(image, decoder, slot, functions, literals) if literals else None
            if reads:
                _, target = slots[slot]
                result[slot] = (target, dict(kind="private_pointer_initializer", slot=slot, initializer=target,
                    reads=reads, scope="GNU C -O0 internal object, C pointer provenance, literal-pool addresses, ELF initial RAM, no external writers"))
    except (ELFError, DWARFError, KeyError, TypeError, ValueError):
        return {}
    return result
