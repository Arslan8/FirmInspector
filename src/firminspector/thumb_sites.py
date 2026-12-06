"""Recover direct service transfers from linked Cortex-M code using Capstone.

A quick encoding search locates potential calls. Its output may include inline
data. Only a verified instruction reached from a code entry becomes a site.
When symbols are available, function sizes restrict decoding to candidate
callers. On a stripped image we also discover further callers by following
direct calls from the reset entry, vectors and identified function entries.
"""
from array import array
from bisect import bisect_right
from dataclasses import dataclass
from functools import partial
import struct
from .cortexm_vectors import reset_vectors
from sys import byteorder

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A
from elftools.elf.elffile import ELFFile

from .call_context import _private_frame, recover_forwarded
from .linked.freertos.caller_facts import _computed_jump, _incoming_states, _it_members, _return, _step
from .linked.freertos.switch import decode_tables


@dataclass
class Region:
    address: int
    data: bytes
    executable: bool
    writable: bool

    @property
    def end(self):
        return self.address + len(self.data)


def _disjoint_extents(extents):
    """Yield intervals that overlap no other interval, including enclosing ones."""
    ordered = sorted(extents)
    previous_end = 0
    for i, item in enumerate(ordered):
        lo, hi = item[:2]
        if previous_end <= lo and (i + 1 == len(ordered) or hi <= ordered[i + 1][0]):
            yield item
        previous_end = max(previous_end, hi)


class Image:
    def __init__(self, stream, functions):
        elf = ELFFile(stream)
        attr = elf.get_section_by_name(".ARM.attributes")
        values = {}
        file_abi = False
        special_r9 = False
        if attr and hasattr(attr, "iter_subsections"):
            for subsection in attr.iter_subsections():
                for group in subsection.iter_subsubsections():
                    attributes = {a.tag: a.value for a in group.iter_attributes()}
                    values.update(attributes)
                    if subsection.header["vendor_name"] == "aeabi":
                        file_abi |= group.header.tag == "TAG_FILE"
                        special_r9 |= "TAG_NODEFAULTS" in attributes or attributes.get("TAG_ABI_PCS_R9_USE", 0) != 0
        # Under AEABI the omitted public tag defaults to zero (R9 is callee-saved V6).
        self.r9_preserved = file_abi and not special_r9
        arm = (elf["e_machine"] == "EM_ARM" and elf.elfclass == 32 and
               elf.little_endian and elf["e_type"] == "ET_EXEC")
        profile = values.get("TAG_CPU_ARCH_PROFILE")
        m_profile = profile == ord("M") or values.get("TAG_CPU_NAME") in (
            "6-M", "6S-M", "7E-M", "7-M", "8-M.MAIN", "8-M.BASE")
        vectors = reset_vectors(elf) if arm and not attr else set()
        self.isa_evidence = "elf_attributes" if arm and m_profile else "reset_vector_table" if vectors else None
        self.supported = self.isa_evidence is not None
        self.regions = []
        self.functions = dict(functions)
        self.sizes = {}
        self.roots = set(vectors)
        self.mode = {}
        self.switch_tables = {}
        self._switch_owners = set()
        if not self.supported:
            return
        section_spans = []
        data_sections = {}
        for index, section in enumerate(elf.iter_sections()):
            if not section["sh_flags"] & 2 or not section.data_size:
                continue
            lo = section["sh_addr"]
            hi = lo + section.data_size
            section_spans.append((lo, hi, index))
            # Exclude executable and thread-local storage from absolute data objects.
            if (section["sh_flags"] & (1 | 4 | 0x400) == 1
                    and section["sh_type"] in ("SHT_PROGBITS", "SHT_NOBITS")):
                data_sections[index] = (lo, hi)
            if section["sh_type"] != "SHT_NOBITS":
                self.regions.append(Region(section["sh_addr"], section.data(),
                                           bool(section["sh_flags"] & 4), bool(section["sh_flags"] & 1)))
        data_sections = {i: (lo, hi) for lo, hi, i in _disjoint_extents(section_spans)
                         if i in data_sections}
        self.writable_data_ranges = tuple(data_sections.values())
        # A one-word section also bounds the storage when symbols were stripped.
        candidates = {(lo, hi) for lo, hi in data_sections.values() if hi - lo == 4 and lo % 4 == 0}
        objects = set(candidates)
        self.regions.sort(key=lambda r: r.address)
        self.bases = [r.address for r in self.regions]
        for name in (".symtab", ".dynsym"):
            table = elf.get_section_by_name(name)
            if not table:
                continue
            for sym in table.iter_symbols():
                addr = sym["st_value"]
                if not isinstance(sym["st_shndx"], int):
                    continue
                if sym["st_info"]["type"] == "STT_OBJECT" and sym["st_size"]:
                    end = addr + sym["st_size"]
                    objects.add((addr, end))
                    section = data_sections.get(sym["st_shndx"])
                    if (sym["st_size"] == 4 and addr % 4 == 0 and section
                            and section[0] <= addr and end <= section[1]):
                        candidates.add((addr, end))
                if sym.name.partition(".")[0] in ("$t", "$d", "$a"):
                    self.mode[addr] = sym.name.partition(".")[0]
                if sym["st_info"]["type"] == "STT_FUNC" and addr & 1:
                    entry = addr & ~1
                    self.functions.setdefault(entry, sym.name)
                    if sym["st_size"]:
                        self.sizes[entry] = sym["st_size"]
        # A small label inside a larger object, e.g. an RTOS stack array, is
        # insufficient evidence for a distinct global allocation.
        self.isolated_data_words = {lo for lo, hi in _disjoint_extents(objects)
                                    if (lo, hi) in candidates}
        self.modes = sorted(self.mode)
        self.roots.add(elf["e_entry"] & ~1)
        # Some vendor scripts merge vectors into .text. Admit first words as
        # exception vectors only for a section which has a plausible initial SP.
        for section in elf.iter_sections():
            if not section["sh_flags"] & 2 or section["sh_type"] == "SHT_NOBITS":
                continue
            if section.name not in (".isr_vector", ".vectors", ".vector_table", ".text", ".rom_start"):
                continue
            data = section.data()[:256]
            if len(data) < 8:
                continue
            sp, reset = struct.unpack_from("<II", data)
            if sp & 3 or not (0x10000000 <= sp <= 0x40000000) or not reset & 1 or not self.code(reset & ~1):
                continue
            for (word,) in struct.iter_unpack("<I", data[4:len(data) & ~3]):
                if word & 1 and self.code(word & ~1):
                    self.roots.add(word & ~1)
        self.boot_roots = self.roots.copy()
        self.roots.update(self.functions)
        self.starts = sorted(self.sizes)

    def region(self, pc, length=1):
        index = bisect_right(self.bases, pc) - 1
        if index >= 0 and pc + length <= self.regions[index].end:
            return self.regions[index]
        return None

    def code(self, pc):
        region = self.region(pc, 2)
        if not region or not region.executable:
            return False
        i = bisect_right(self.modes, pc) - 1
        return i < 0 or self.modes[i] < region.address or self.mode[self.modes[i]] == "$t"

    def word(self, addr):
        region = self.region(addr, 4)
        if region and not region.writable and addr % 4 == 0:
            return struct.unpack_from("<I", region.data, addr-region.address)[0]
        return None

    def string(self, addr):
        if not isinstance(addr, int):
            return None
        r = self.region(addr)
        if not r or r.writable:
            return None
        buf = r.data[addr-r.address:addr-r.address+128]
        text, sep, _ = buf.partition(b"\0")
        if sep and text and all(0x20 <= value < 0x7f for value in text):
            return text.decode("ascii")
        return None

    def owner(self, pc):
        i = bisect_right(self.starts, pc) - 1
        if i >= 0 and pc < self.starts[i] + self.sizes[self.starts[i]]:
            return self.starts[i]
        return None


def candidate_sites(image, targets):
    """Decode immediate BL and tail B/B.W encodings in little-endian Thumb."""
    result = {}
    for region in image.regions:
        if not region.executable:
            continue
        half = array("H", region.data[:len(region.data) & ~1])
        if byteorder != "little":
            half.byteswap()
        for i in range(len(half)):
            first = half[i]
            if first & 0xf800 == 0xe000:
                off = ((first & 0x7ff) << 1)
                if off & 0x800:
                    off -= 0x1000
            elif first & 0xf800 == 0xf000 and i + 1 < len(half):
                second = half[i + 1]
                if second & 0xd000 not in (0x9000, 0xd000):
                    continue
                sign = (first >> 10) & 1
                i1 = 1 ^ sign ^ ((second >> 13) & 1)
                i2 = 1 ^ sign ^ ((second >> 11) & 1)
                off = ((sign << 24) | (i1 << 23) | (i2 << 22) |
                       ((first & 0x3ff) << 12) | ((second & 0x7ff) << 1))
                if sign:
                    off -= 1 << 25
            else:
                continue
            pc = region.address + i * 2
            dst = pc + 4 + off
            if dst in targets and image.code(pc):
                result[pc] = dst
    return result


def _mapped_switches(image, decoder, start):
    """Prove cases inside an ELF-sized Thumb function using its code/data mapping symbols."""
    if start in image._switch_owners or start not in image.sizes:
        return
    image._switch_owners.add(start)
    end = start + image.sizes[start]
    region = image.region(start, end - start)
    if not region or region.writable:
        return
    body = {}
    pc = start
    while pc < end:
        idx = bisect_right(image.modes, pc)
        if not idx or image.modes[idx - 1] < region.address:
            return
        mode = image.mode[image.modes[idx - 1]]
        bound = min(end, image.modes[idx]) if idx < len(image.modes) else end
        if mode == "$t":
            data = region.data[pc - region.address:bound - region.address]
            for ins in decoder.disasm(data, pc):
                body[ins.address] = ins
                pc += ins.size
            if pc != bound:
                return
        elif mode != "$d":
            return
        pc = bound

    def read_table(addr, size):
        idx = bisect_right(image.modes, addr)
        bound = min(end, image.modes[idx]) if idx < len(image.modes) else end
        if (idx and start <= addr < addr + size <= bound
                and image.mode[image.modes[idx - 1]] == "$d"):
            return region.data[addr - region.address:addr - region.address + size]
        return None

    branches = {ins.operands[-1].imm & 0xffffffff for ins in body.values()
                if ins.id in (A.ARM_INS_BL, A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ)}
    entries = branches | image.roots.intersection(body)
    tables, refused = decode_tables(body, entries, read_table, _it_members(body), stack_spills=True)
    # An unresolved register/table jump could bypass the bounds check.
    if refused or any(_computed_jump(ins) and ins.address not in tables for ins in body.values()):
        return
    image.switch_tables.update(tables)


def decode_function(image, decoder, start, global_seen=None, *, limit=None):
    queue = [start]
    region = image.region(start)
    if not region:
        return {}, set(), False
    end = min(start + image.sizes.get(start, region.end-start), region.end)
    if limit is not None:
        end = min(end, start + limit)
    insns, callees = {}, set()
    unresolved = False
    while queue:
        pc = queue.pop()
        while start <= pc < end and pc not in insns and image.code(pc):
            if pc != start and (pc in image.functions or (global_seen is not None and pc in global_seen)):
                break
            idx = pc - region.address
            block = region.data[idx:min(idx+96, end-region.address)]
            before = pc
            for ins in decoder.disasm(block, pc):
                if ins.address in insns or not image.code(ins.address):
                    break
                if ins.address != start and ins.address in image.functions:
                    break
                insns[ins.address] = ins
                pc = ins.address + ins.size
                if ins.id in (A.ARM_INS_BL, A.ARM_INS_B):
                    dst = ins.operands[0].imm & 0xffffffff
                    if ins.id == A.ARM_INS_BL or dst in image.functions or not start <= dst < end:
                        if image.code(dst):
                            callees.add(dst)
                    else:
                        queue.append(dst)
                    if ins.id == A.ARM_INS_B and ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID):
                        pc = end
                        break
                elif ins.id in (A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
                    queue.append(ins.operands[-1].imm & 0xffffffff)
                elif limit is None and ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH):
                    _mapped_switches(image, decoder, start)
                    table = image.switch_tables.get(ins.address)
                    if table:
                        queue.extend(table[1])
                    else:
                        unresolved = True
                    pc = end
                    break
                elif _return(ins) or _computed_jump(ins):
                    unresolved |= _computed_jump(ins)
                    if ins.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID):
                        pc = end
                        break
            if before == pc:
                break
    return insns, callees, unresolved


def workload_transfer(ins, regs, stack, literals, immutable_word, *, isolated_words=(), private_frame=False,
                      aligned_calls=(), read_at=None):
    """Track outgoing stack words across ordinary stores to distinct linked objects."""
    operands = ins.operands
    if ins.id == A.ARM_INS_STR and len(operands) == 2 and not ins.writeback and stack:
        dst = operands[1]
        if dst.type == A.ARM_OP_MEM and not dst.mem.index and not dst.subtracted:
            base = regs.get(dst.mem.base)
            address = base + dst.mem.disp if base is not None else None
            if private_frame and address in isolated_words:
                # A plain STR changes no registers. A separately allocated word
                # cannot contain this function's nonescaping ABI frame.
                return
            if ins.address in aligned_calls and address in isolated_words:
                # SP is 8-byte aligned at the following public AAPCS
                # interface. An aligned RAM word at the other residue cannot
                # overlap this outgoing stack word, even if the frame escaped.
                for offset in list(stack):
                    if offset % 8 == address % 8:
                        del stack[offset]
                return
    if ins.id == A.ARM_INS_STRD and len(operands) == 3:
        pair = operands[:2]
        mem = operands[2]
        if (all(op.type == A.ARM_OP_REG for op in pair) and mem.type == A.ARM_OP_MEM
                and mem.mem.base == A.ARM_REG_SP and not mem.mem.index and not ins.writeback
                and mem.mem.disp >= 0 and mem.mem.disp % 4 == 0):
            for i, reg in enumerate(pair):
                slot = mem.mem.disp + i * 4
                if reg.reg in regs:
                    stack[slot] = regs[reg.reg]
                else:
                    stack.pop(slot, None)
            return
    if read_at is not None and ins.id == A.ARM_INS_LDR:
        immutable_word = partial(read_at, ins.address)
    _step(ins, regs, stack, literals, immutable_word)


def indirect_entries(image):
    """Function tables can make otherwise unreachable indirect dispatchers inspectable.

    Require adjacent aligned Thumb pointers into executable memory and a
    recognizable LR-saving function prologue at the candidate target.
    """
    roots = {}
    for region in image.regions:
        if region.writable:
            continue
        offset = -region.address % 4
        data = memoryview(region.data)[offset:]
        last = None
        for idx, (pointer,) in enumerate(struct.iter_unpack("<I", data[:len(data) & ~3])):
            if not pointer & 1 or not image.code(pointer - 1):
                last = None
                continue
            if last is not None:
                slot = region.address + offset + idx * 4
                for start, address in ((last - 1, slot - 4), (pointer - 1, slot)):
                    if start in roots:
                        continue
                    target = image.region(start, 4)
                    if target:
                        lo, hi = struct.unpack_from("<HH", target.data, start - target.address)
                        if lo & 0xff00 == 0xb500 or lo == 0xe92d and hi & 0x4000:
                            roots[start] = address
            last = pointer
    return roots


def _pre_call_stores(insns, public_calls):
    """Word stores followed by straight-line, SP-preserving setup for a public call."""
    ending_at = {pc + ins.size: ins for pc, ins in insns.items()}
    stores = set()
    moves = (A.ARM_INS_MOV, A.ARM_INS_MOVW, A.ARM_INS_MOVT, A.ARM_INS_ADD, A.ARM_INS_ADDW,
             A.ARM_INS_SUB, A.ARM_INS_SUBW)
    for call in public_calls:
        pc = call
        while (ins := ending_at.get(pc)) is not None:
            args = ins.operands
            if ins.id == A.ARM_INS_STR and not ins.writeback:
                stores.add(ins.address)
            elif not (ins.id in moves and args[0].type == A.ARM_OP_REG
                      and A.ARM_REG_R0 <= args[0].reg <= A.ARM_REG_R12):
                break
            pc = ins.address
    return stores


def workload_states(image, start, insns, read_at=None, public_calls=()):
    """Evaluate the caller with a policy for loading words from guest memory."""
    literal = {}
    for pc, ins in insns.items():
        if ins.id == A.ARM_INS_LDR and len(ins.operands) == 2:
            op = ins.operands[1]
            if op.type == A.ARM_OP_MEM and op.mem.base == A.ARM_REG_PC and not op.mem.index:
                value = image.word(((pc + 4) & ~3) + op.mem.disp)
                if value is not None:
                    literal[pc] = value
    private = bool(image.isolated_data_words) and _private_frame(insns)
    transfer = partial(workload_transfer, isolated_words=image.isolated_data_words, private_frame=private, read_at=read_at,
                       aligned_calls=_pre_call_stores(insns, public_calls))
    return _incoming_states(insns, {start}, {}, _it_members(dict(sorted(insns.items()))),
                            image.switch_tables, literal, immutable_word=image.word, aapcs_calls=True,
                            r9_preserved=image.r9_preserved, transfer=transfer)


def find_calls(image, apis, requested, task_entries):
    potential = candidate_sites(image, apis)
    owners = set(filter(lambda n: n is not None, map(image.owner, potential)))
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    found = {}
    visited = {}
    explored = set()
    pending = [(start, None) for start in sorted(owners)]
    search_without_symbols = any(image.owner(site) is None for site in potential)
    if search_without_symbols:
        pending.extend((start, None) for start in sorted(image.roots))
    try_tables = search_without_symbols
    while pending or try_tables:
        if not pending:
            try_tables = False
            if set(potential) <= found.keys():
                break
            for entry, table_slot in sorted(indirect_entries(image).items()):
                if entry not in explored:
                    pending.append((entry, dict(kind="readonly_function_table", entry=entry, source=table_slot)))
            if not pending:
                break
        start, origin = pending.pop()
        if start in explored or not image.code(start):
            continue
        explored.add(start)
        insns, callees, unresolved_jump = decode_function(image, decoder, start, visited)
        visited.update(dict.fromkeys(insns, start))
        if search_without_symbols:
            pending.extend((dst, origin) for dst in sorted(callees - explored))
        sites = [(pc, potential[pc]) for pc in insns.keys() & potential.keys()
                 if insns[pc].id in (A.ARM_INS_BL, A.ARM_INS_B) and
                 (insns[pc].operands[0].imm & 0xffffffff) == potential[pc]]
        if not sites:
            continue
        # Stack alignment at a public ABI boundary only constrains a path
        # that must actually reach that boundary, not a predicated call.
        conditional = _it_members(dict(sorted(insns.items())))
        public_calls = [pc for pc, _ in sites if insns[pc].id == A.ARM_INS_BL and pc not in conditional
                        and insns[pc].cc in (A.ARM_CC_AL, A.ARM_CC_INVALID)]
        states = workload_states(image, start, insns, public_calls=public_calls) if not unresolved_jump else {}
        for site, dst in sites:
            if site in found or start == dst:
                continue
            regs, stack = states.get(site, ({}, {}))
            words = [regs.get(r) for r in (A.ARM_REG_R0, A.ARM_REG_R1, A.ARM_REG_R2, A.ARM_REG_R3)]
            words.extend(stack.get(4*i) for i in range(7))
            found[site] = (site, start, dst, words, {}, origin)
            entry_slot = task_entries.get(dst)
            if search_without_symbols and entry_slot is not None:
                entry = words[entry_slot]
                if isinstance(entry, int) and entry & 1 and image.code(entry - 1):
                    pending.append((entry - 1, dict(kind="registered_task_entry", entry=entry - 1, source=site)))
    rows = [found[pc] for pc in sorted(found)]
    recover_forwarded(image, rows, requested, visited, explored,
                      lambda owner: decode_function(image, decoder, owner), candidate_sites)
    return rows
