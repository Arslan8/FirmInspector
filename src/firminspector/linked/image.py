"""Read-only view for the symbol-backed Thumb service proof engine."""
from io import BytesIO
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection


class LinkedImage:
    def __init__(self, path, *, use_dwarf=True):
        self.path = self.symbol_path = Path(path)
        self.data = self.path.read_bytes()
        self.elf = ELFFile(BytesIO(self.data))
        if (self.elf.elfclass != 32 or not self.elf.little_endian or
                self.elf["e_machine"] != "EM_ARM" or self.elf["e_type"] != "ET_EXEC"):
            raise ValueError("expected a linked 32-bit little-endian ARM executable")
        self.loads = [p for p in self.elf.iter_segments() if p["p_type"] == "PT_LOAD"]
        for p in self.loads:
            if p["p_filesz"] > p["p_memsz"] or p["p_offset"] + p["p_filesz"] > len(self.data):
                raise ValueError("invalid ELF load segment")
        self.symbols = {}
        for table in self.elf.iter_sections():
            if isinstance(table, SymbolTableSection):
                for s in table.iter_symbols():
                    if s.name and isinstance(s["st_shndx"], int):
                        self.symbols.setdefault(s.name, set()).add((
                            s["st_value"], s["st_size"], s["st_info"]["type"]))
        self.edits = ()
        self.use_dwarf = use_dwarf

    def read(self, address, size):
        matches = [p for p in self.loads if p["p_vaddr"] <= address
                   and address + size <= p["p_vaddr"] + p["p_filesz"]]
        if len(matches) != 1 or size < 1:
            raise ValueError(f"ambiguous or unavailable loaded bytes at {address:#x}")
        p = matches[0]
        start = p["p_offset"] + address - p["p_vaddr"]
        return self.data[start:start + size]

    def symbol(self, name):
        entries = self.symbols.get(name, ())
        if len(entries) != 1:
            raise ValueError(f"missing or ambiguous linked symbol {name!r}")
        value, size, _ = next(iter(entries))
        return value, size
