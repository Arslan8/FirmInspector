"""Read a uniquely mapped immutable Thumb literal."""
from bisect import bisect_right

_SHF_WRITE, _SHF_ALLOC = 1, 2


def _readonly_sections(image):
    """Sorted (start, end) of allocated PROGBITS sections without SHF_WRITE, cached on the image."""
    cached = getattr(image, "_readonly_sections", None)
    if cached is None:
        elf = getattr(image, "elf", None)
        cached = sorted((s["sh_addr"], s["sh_addr"] + s["sh_size"]) for s in (elf.iter_sections() if elf else ())
                        if s["sh_type"] == "SHT_PROGBITS" and s["sh_size"]
                        and s["sh_flags"] & (_SHF_WRITE | _SHF_ALLOC) == _SHF_ALLOC)
        image._readonly_sections = cached
    return cached


def _in_readonly_section(image, lo, hi):
    sections = _readonly_sections(image)
    n = bisect_right(sections, (lo, float("inf")))
    return bool(n) and sections[n - 1][0] <= lo and hi <= sections[n - 1][1]


def read_linked_data(image, lo, size, maps, starts):
    """Read a mapped literal/table in a uniquely mapped read-only code image.

    The segment must be readable and executable. A segment that is also
    writable qualifies only where one allocated section without SHF_WRITE
    holds every byte: GNU ld gives a segment the union of its sections'
    flags, so one writable table placed after the code (Zephyr's
    ``_static_thread_data_area``, a ``.copy.table``) marks the whole flash
    segment RWE.
    """
    hi = lo + size
    n = bisect_right(starts, lo)
    if (size <= 0 or not n or maps[starts[n-1]] != {"$d"}
            or n < len(starts) and starts[n] < hi):
        return None
    owners = [p for p in image.loads if p["p_vaddr"] < hi and lo < p["p_vaddr"] + p["p_memsz"]]
    if len(owners) != 1:
        return None
    seg = owners[0]
    if (seg["p_flags"] & 5 != 5 or seg["p_paddr"] != seg["p_vaddr"]
            or lo < seg["p_vaddr"] or hi > seg["p_vaddr"] + seg["p_filesz"]):
        return None
    if seg["p_flags"] & 2 and not _in_readonly_section(image, lo, hi):
        return None
    if any(p["p_paddr"] != p["p_vaddr"] and p["p_paddr"] < hi
           and lo < p["p_paddr"] + p["p_filesz"] for p in image.loads):
        return None
    return image.read(lo, size)
