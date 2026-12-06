"""Read a uniquely mapped immutable Thumb literal."""
from bisect import bisect_right


def read_linked_data(image, lo, size, maps, starts):
    """Read a mapped literal/table in a uniquely mapped read-only code image."""
    hi = lo + size
    n = bisect_right(starts, lo)
    if (size <= 0 or not n or maps[starts[n-1]] != {"$d"}
            or n < len(starts) and starts[n] < hi):
        return None
    owners = [p for p in image.loads if p["p_vaddr"] < hi and lo < p["p_vaddr"] + p["p_memsz"]]
    if len(owners) != 1:
        return None
    seg = owners[0]
    if (seg["p_flags"] & 7 != 5 or seg["p_paddr"] != seg["p_vaddr"]
            or lo < seg["p_vaddr"] or hi > seg["p_vaddr"] + seg["p_filesz"]):
        return None
    if any(p["p_paddr"] != p["p_vaddr"] and p["p_paddr"] < hi
           and lo < p["p_paddr"] + p["p_filesz"] for p in image.loads):
        return None
    return image.read(lo, size)
