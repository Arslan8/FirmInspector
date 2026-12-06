"""Read the linked Thumb code, symbols, vectors and immutable data used for task discovery.

Adapted from FastDyn's Apache-2.0 ELF reader. Copyright 2026, PSecLab.
"""

from __future__ import annotations

import bisect
import hashlib
import io
import os
from dataclasses import dataclass, field
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection


def thumb_decoder() -> Cs:
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    return decoder


class GuestImageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class GuestFunc:
    name: str
    start: int  # Thumb bit cleared
    end: int  # exclusive
    source: str = "elf_symtab"

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class CopyOrigin:
    """An RTOS-stage copy of ``original`` (writer ``.firmbolt.rtos.origins`` row).

    ``instruction_map`` pairs each copied original PC with its copy PC.
    ``inlined`` holds ``(original site, callee, tail)`` for each call the copy
    replaced by an inlined body; the body starts at the site's copy PC.
    ``entries`` are interior copy PCs entered from outside the copy.
    """
    start: int
    original: int
    instruction_map: tuple[tuple[int, int], ...]
    inlined: tuple[tuple[int, int, bool], ...] = ()
    entries: tuple[int, ...] = ()

    @property
    def entered_at_start(self) -> bool:
        """Entered only at its start, which is its original's entry (direct
        callers or a task registration), not from inside the original."""
        return not self.entries and any(copy == self.start for _, copy in self.instruction_map)


@dataclass(frozen=True)
class GuestImage:
    path: str
    sha256: str  # "sha256:<hex>" of the file bytes
    segments: tuple[tuple[int, bytes], ...]  # (vaddr, file bytes) of PT_LOAD with filesz
    exec_ranges: tuple[tuple[int, int], ...]  # [start, end) of executable PT_LOADs
    funcs: tuple[GuestFunc, ...]  # sorted by start
    mapping: tuple[tuple[int, str], ...]  # sorted (addr, "t"|"a"|"d")
    _starts: list[int] = field(default_factory=list, repr=False, compare=False)

    # Read-only allocated section or segment bytes. A writable initializer alone
    # is insufficient evidence for a value at a later registration.
    readonly_ranges: tuple[tuple[int, int], ...] = ()

    exception_entries: frozenset[int] = frozenset()
    thumb_entries: frozenset[int] = frozenset()
    text_sections: tuple[tuple[int, int], ...] = ()
    little_endian: bool = True
    # Only entries whose local function aliases agree on one ELF STT_FILE.
    local_function_sources: tuple[tuple[int, str], ...] = ()
    # Functions appended by the RTOS stage: (start, kind, original start or None).
    # A "copy" has its original's semantics. An "adapter" is new code that its
    # callers enter as they would its original (an API it stands for). Other
    # kinds are new code.
    origins: tuple[tuple[int, str, int | None], ...] = ()
    copies: tuple[CopyOrigin, ...] = ()
    _origins: dict = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._starts[:] = [f.start for f in self.funcs]
        self._origins.update((start, (kind, original)) for start, kind, original in self.origins)

    def origin(self, start: int) -> tuple[str, int | None] | None:
        """(kind, original) for a function emitted by the RTOS stage, else None."""
        return self._origins.get(start)

    @property
    def stripped(self) -> bool:
        return not self.funcs

    def read(self, vaddr: int, n: int) -> bytes | None:
        for base, data in self.segments:
            if base <= vaddr and vaddr + n <= base + len(data):
                return data[vaddr - base:vaddr - base + n]
        return None

    def func_at(self, vaddr: int) -> GuestFunc | None:
        """The ``STT_FUNC`` whose ``[start, end)`` contains ``vaddr`` (closest start wins)."""
        i = bisect.bisect_right(self._starts, vaddr) - 1
        while i >= 0:
            f = self.funcs[i]
            if f.start <= vaddr < f.end:
                return f
            if vaddr - f.start > 1 << 20:  # no symbol covers this far
                break
            i -= 1
        return None

    def code_ranges(self) -> list[tuple[int, int]]:
        """``[start, end)`` ranges marked ``$t`` by the mapping symbols, clipped to the
        executable segments. Without mapping symbols: the executable segments."""
        out: list[tuple[int, int]] = []
        if not self.mapping:
            return list(self.exec_ranges)
        for k, (addr, kind) in enumerate(self.mapping):
            if kind != "t":
                continue
            end = self.mapping[k + 1][0] if k + 1 < len(self.mapping) else None
            for lo, hi in self.exec_ranges:
                if lo <= addr < hi:
                    out.append((addr, hi if end is None else min(end, hi)))
                    break
        return [(a, b) for a, b in out if b > a]


def load_guest_image(path: str | os.PathLike) -> GuestImage:
    path = os.path.realpath(path)

    data = Path(path).read_bytes()
    sha = "sha256:" + hashlib.sha256(data).hexdigest()

    elf = ELFFile(io.BytesIO(data))
    if elf.header["e_machine"] != "EM_ARM":
        raise GuestImageError(f"{path}: not an ARM ELF ({elf.header['e_machine']})")
    segs: list[tuple[int, bytes]] = []
    exe: list[tuple[int, int]] = []
    readonly = []
    for seg in elf.iter_segments():
        if seg["p_type"] != "PT_LOAD":
            continue
        if seg["p_filesz"]:
            segs.append((seg["p_vaddr"], seg.data()))
            if not seg["p_flags"] & 2:
                readonly.append((seg["p_vaddr"], seg["p_vaddr"] + seg["p_filesz"]))
        if seg["p_flags"] & 1:
            exe.append((seg["p_vaddr"], seg["p_vaddr"] + seg["p_memsz"]))
    funcs: dict[tuple[int, str], GuestFunc] = {}
    mapping: dict[int, str] = {}
    function_sources: dict[int, set[str | None]] = {}
    local_file = None
    tab = elf.get_section_by_name(".symtab")
    if isinstance(tab, SymbolTableSection):
        for s in tab.iter_symbols():
            if s["st_shndx"] == "SHN_UNDEF":
                continue
            nm = s.name or ""
            typ = s["st_info"]["type"]
            if typ == "STT_FILE":
                local_file = nm or None
            elif typ == "STT_FUNC":
                owner = local_file if s["st_info"]["bind"] == "STB_LOCAL" else None
                function_sources.setdefault(s["st_value"] & ~1, set()).add(owner)
            if nm in ("$t", "$a", "$d") or nm.startswith(("$t.", "$a.", "$d.")):
                mapping[s["st_value"]] = nm[1]
                continue
            if typ == "STT_FUNC" and nm and s["st_size"] > 0:
                st = s["st_value"] & ~1
                funcs.setdefault((st, nm), GuestFunc(nm, st, st + s["st_size"]))
    exception_entries = set()
    thumb_entries = {elf.header["e_entry"] & ~1} if elf.header["e_entry"] & 1 else set()
    text_sections = []
    for sec in elf.iter_sections():
        if sec["sh_flags"] & 6 == 6 and sec["sh_type"] == "SHT_PROGBITS":
            text_sections.append((sec["sh_addr"], sec["sh_addr"] + sec["sh_size"]))
        # Some linkers combine code and writable data in a single RWX segment.
        if sec["sh_flags"] & 2 and not sec["sh_flags"] & 1 and sec["sh_type"] == "SHT_PROGBITS":
            readonly.append((sec["sh_addr"], sec["sh_addr"] + sec["sh_size"]))
        if sec.name in (".isr_vector", ".vectors", ".vector_table"):
            table = sec.data()
            # The first words are initial SP and reset. Entries 2+ are exceptions/IRQs.
            for off in range(4, len(table) - 3, 4):
                entry = int.from_bytes(table[off:off + 4], "little" if elf.little_endian else "big")
                if entry & 1:
                    thumb_entries.add(entry & ~1)
                    if off >= 8:
                        exception_entries.add(entry & ~1)
    from ...common.origins import read_origins
    table = read_origins(elf)
    # Honor a row only while its symbol still names that address: a later
    # rewriter (BOLT) may move the copy and keep this section verbatim.
    rows = [f for f in (table or {}).get("functions", ()) if (int(f["start"], 16), f["name"]) in funcs]
    origins = tuple(sorted((int(f["start"], 16), f["kind"], int(f["original"], 16) if f["original"] else None)
                           for f in rows))
    copies = tuple(sorted((CopyOrigin(
        int(f["start"], 16), int(f["original"], 16),
        tuple(sorted((int(a, 16), int(b, 16)) for a, b in f.get("instruction_map", {}).items())),
        tuple((int(i["site"], 16), int(i["callee"], 16), bool(i["tail"])) for i in f.get("inlined", ())),
        tuple(int(e, 16) for e in f.get("entries", ())))
        for f in rows if f["kind"] == "copy" and f["original"]), key=lambda c: c.start))
    return GuestImage(path, sha, tuple(segs), tuple(sorted(exe)),
                      tuple(sorted(funcs.values(), key=lambda f: (f.start, -f.end, f.name))),
                      tuple(sorted(mapping.items())), readonly_ranges=tuple(readonly),
                      exception_entries=frozenset(exception_entries), thumb_entries=frozenset(thumb_entries),
                      text_sections=tuple(sorted(text_sections)), little_endian=elf.little_endian,
                      origins=origins, copies=copies,
                      local_function_sources=tuple((pc, next(iter(owners))) for pc, owners in
                                                   sorted(function_sources.items())
                                                   if len(owners) == 1 and None not in owners))
