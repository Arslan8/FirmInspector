"""Decode sized Thumb functions using ELF code and data mapping symbols."""


class ThumbFunctions:
    def __init__(self, image):
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
        from elftools.elf.elffile import ELFFile

        self.image = image
        self.decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        self.decoder.detail = True
        self.maps = {}
        with image.symbol_path.open("rb") as source:
            elf = ELFFile(source)
            table = elf.get_section_by_name(".symtab")
            if not table:
                raise ValueError("binary rewrite requires Thumb mapping and function symbols")
            for sym in table.iter_symbols():
                kind = sym.name.split(".")[0]
                if kind in ("$t", "$d", "$a"):
                    self.maps.setdefault(sym["st_shndx"], {})[sym["st_value"]] = kind
            self.sections = [(idx, sec["sh_addr"], sec["sh_size"]) for idx, sec in
                             enumerate(elf.iter_sections()) if sec["sh_flags"] & 4]
        self.cache = {}

    def body(self, name):
        if name in self.cache:
            return self.cache[name]
        start, size = self.image.symbol(name)
        if (self.image.symbols.get(name) != {(start, size, "STT_FUNC")} or
                not start & 1 or size < 2):
            raise ValueError(f"{name}: expected sized Thumb function")
        start &= ~1
        end = start + size
        sections = [idx for idx, base, length in self.sections if base <= start < end <= base + length]
        if len(sections) != 1:
            raise ValueError(f"{name}: ambiguous executable section")
        maps = self.maps.get(sections[0], {})
        prior = [pc for pc in maps if pc <= start]
        if not prior or maps[max(prior)] != "$t":
            raise ValueError(f"{name}: missing Thumb mapping")
        raw = self.image.read(start, size)
        blocks = [start, *sorted(pc for pc in maps if start < pc < end), end]
        insns = {}
        for low, high in zip(blocks, blocks[1:]):
            mode = "$t" if low == start else maps[low]
            if mode == "$d":
                continue
            if mode != "$t":
                raise ValueError(f"{name}: unsupported non-Thumb code")
            cursor = low
            for ins in self.decoder.disasm(raw[low-start:high-start], low):
                insns[ins.address] = ins
                cursor += ins.size
            if cursor != high:
                raise ValueError(f"{name}: incomplete Thumb decoding at {cursor:#x}")
        self.cache[name] = (start, raw, insns)
        return self.cache[name]

    def edge(self, name, offset, target):
        base, _, insns = self.body(name)
        ins = insns.get(base + offset)
        if (not ins or ins.size != 4 or ins.mnemonic not in ("bl", "b.w") or
                ins.operands[0].imm != self.image.symbol(target)[0] & ~1):
            raise ValueError(f"{name}+{offset:#x}: expected direct BL/B.W to {target}")
        return ins


def iter_thumb_functions(image):
    """Decode symbol-bounded Thumb code, excluding ELF data mapping intervals."""
    from bisect import bisect_right
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    mappings = {}
    functions = set()
    for name, symbols in image.symbols.items():
        short = name.partition(".")[0]
        for address, size, typ in symbols:
            if short in ("$t", "$d", "$a"):
                mappings.setdefault(address, set()).add(short)
            if typ == "STT_FUNC" and address & 1 and size:
                functions.add((address & ~1, size))
    points = sorted(mappings)
    for entry, size in sorted(functions):
        if not any(s["p_flags"] & 1 and s["p_vaddr"] <= entry and
                   entry + size <= s["p_vaddr"] + s["p_filesz"] for s in image.loads):
            continue
        insns = {}
        pc = entry
        end = entry + size
        while pc < end:
            index = bisect_right(points, pc)
            hi = min(end, points[index]) if index < len(points) else end
            if index and mappings[points[index - 1]] == {"$t"}:
                for ins in decoder.disasm(image.read(pc, hi - pc), pc):
                    insns[ins.address] = ins
            pc = hi
        yield entry, size, insns


def iter_emitted_thumb_functions(image, kinds=("copy", "specialized", "adapter")):
    """Decode the appended functions of ``kinds`` that carry writer metadata, skipping
    their data ranges: ``(entry, size, insns, function)``. A function with interior
    entries is left out: code outside it enters more than its start."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    for function in image.emitted_functions():
        if function.kind not in kinds or function.entries or not image.in_code(function.start,
                                                                                function.end - function.start):
            continue
        insns = {}
        pc = function.start
        for lo, hi in sorted(function.data) + [(function.end, function.end)]:
            if lo > pc:
                for ins in decoder.disasm(image.read(pc, lo - pc), pc):
                    insns[ins.address] = ins
            pc = max(pc, hi)
        yield function.start, function.end - function.start, insns, function


def is_single_pop_pc(ins):
    """LDR.W PC,[SP],#4 is the single-register Thumb POP return encoding."""
    return bytes(ins.bytes) == b"\x5d\xf8\x04\xfb"

def copyable_carry_instruction(ins):
    """GPR-only Cortex-M carry arithmetic has no PC-relative operands or fixups."""
    from capstone import arm as A

    if ins.id not in (A.ARM_INS_ADC, A.ARM_INS_SBC, A.ARM_INS_RRX):
        return False
    return all(op.type == A.ARM_OP_IMM or
               (op.type == A.ARM_OP_REG and A.ARM_REG_R0 <= op.reg <= A.ARM_REG_R12
                and op.shift.type in (A.ARM_SFT_INVALID, A.ARM_SFT_ASR, A.ARM_SFT_LSL,
                                      A.ARM_SFT_LSR, A.ARM_SFT_ROR, A.ARM_SFT_RRX))
               for op in ins.operands)
