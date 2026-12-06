"""Read evidence from the inspected image. External symbol servers are never queried."""
from collections import defaultdict
from dataclasses import dataclass

from elftools.elf.sections import SymbolTableSection


@dataclass(frozen=True)
class Object:
    name: str
    addr: int
    size: int
    source: str


class Image:
    def __init__(self, elf):
        self.elf = elf
        self.machine = elf["e_machine"]
        self.order = "little" if elf.little_endian else "big"
        self.sections = [s for s in elf.iter_sections() if s["sh_flags"] & 2 and s["sh_size"]]
        self.fn = {}
        self.names = defaultdict(set)
        self.objects = defaultdict(list)
        self.constants = defaultdict(set)
        self.static_sections = {}
        self.exec_sections = []
        self.loaded = []
        for s in self.sections:
            self.static_sections[s.name] = s
            if s["sh_type"] != "SHT_NOBITS":
                data = s.data()
                self.loaded.append((s["sh_addr"], data))
                if s["sh_flags"] & 4:
                    self.exec_sections.append((s["sh_addr"], data))
            for prefix in (".bss.", ".data.", ".text."):
                if s.name.startswith(prefix):
                    name = s.name[len(prefix):]
                    # Sections retain linker names in many strip-all ELFs.
                    if prefix != ".text.":
                        self.add_object(name, s["sh_addr"], s["sh_size"], "section")
                    elif name and s["sh_flags"] & 4:
                        self.names[name].add("section")
                    break
        allocated = {i for i, s in enumerate(elf.iter_sections()) if s["sh_flags"] & 2}
        for s in elf.iter_sections():
            if not isinstance(s, SymbolTableSection):
                continue
            for sym in s.iter_symbols():
                name, kind, ix = sym.name, sym["st_info"]["type"], sym["st_shndx"]
                if not name:
                    continue
                if ix == "SHN_ABS":
                    self.constants[name].add(sym["st_value"])
                if ix not in allocated:
                    continue
                if kind == "STT_FUNC":
                    addr = sym["st_value"] & ~1 if self.machine == "EM_ARM" else sym["st_value"]
                    self.fn.setdefault(addr, name)
                    self.names[name].add("symbol")
                elif kind == "STT_OBJECT":
                    self.add_object(name, sym["st_value"], sym["st_size"], "symbol")

    def add_object(self, name, addr, size, source):
        if size:
            self.objects[name].append(Object(name, addr, size, source))
        self.names[name].add(source)

    def read(self, addr, length):
        for start, data in self.loaded:
            if start <= addr and addr + length <= start + len(data):
                return data[addr - start:addr - start + length]
        return None

    def cstring(self, address, limit=128):
        for start, data in self.loaded:
            if start <= address < start + len(data):
                raw = data[address - start:address - start + limit]
                word, sep, _ = raw.partition(b"\0")
                if sep and word and all(32 <= c < 127 for c in word):
                    return word.decode("ascii")
        return None

    def contains(self, addr, flag):
        return any(s["sh_flags"] & flag and s["sh_addr"] <= addr < s["sh_addr"] + s["sh_size"]
                   for s in self.sections)
