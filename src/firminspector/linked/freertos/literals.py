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


def direct_services_kernel(image):
    """Whether catalog train 2's analysis refinements apply to this image.

    Only images of the six direct-services kernels qualify. FreeRTOS images,
    and images with no kernel, keep catalog train 1's rules everywhere: the
    writable-segment literals here, the call-word rules in ``caller_facts``
    and the entry-scan rules in ``caller_entries``, so their receipts and
    outputs do not change.
    """
    cached = getattr(image, "_direct_services_kernel", None)
    if cached is None:
        from ..providers import verified_matches
        matches = verified_matches(image)
        cached = bool(matches) and "freertos" not in matches
        image._direct_services_kernel = cached
    return cached


def read_linked_data(image, lo, size, maps, starts):
    """Read a mapped literal/table in a uniquely mapped read-only code image.

    The segment must be readable and executable, and its file image must sit
    at its run address (not copied to RAM). For one of the six
    direct-services kernels (``direct_services_kernel``) a segment that
    is also writable qualifies where one allocated section without SHF_WRITE
    holds every byte: GNU ld gives a segment the union of its sections'
    flags, so one writable table placed after the code (Zephyr's
    ``_static_thread_data_area``, a ``.copy.table``) marks the whole flash
    segment RWE. The ``immutable_literals`` contract covers those read-only
    sections wherever they run, as it covers an R-X segment: a load-in-place
    image in RAM qualifies too, because the program never writes them.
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
    if seg["p_flags"] & 2 and not (_in_readonly_section(image, lo, hi) and direct_services_kernel(image)):
        return None
    if any(p["p_paddr"] != p["p_vaddr"] and p["p_paddr"] < hi
           and lo < p["p_paddr"] + p["p_filesz"] for p in image.loads):
        return None
    return image.read(lo, size)
