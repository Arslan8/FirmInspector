"""Recognize an architectural Cortex-M vector table in a mapped ELF image."""
import struct


def reset_vectors(elf):
    """Return vector entries only when the table agrees with the ELF entry.

    Wrapped raw flash often has no build attributes or original section names.
    This fallback verifies the reset address, initial MSP, core exception slots
    and executable bounds. It never infers a particular Cortex-M CPU model.
    """
    executable = []
    candidates = []
    for section in elf.iter_sections():
        if section["sh_type"] != "SHT_PROGBITS" or not section["sh_flags"] & 2:
            continue
        base = section["sh_addr"]
        size = section["sh_size"]
        if section["sh_flags"] & 4:
            executable.append((base, base + size))
        if size >= 64 and base % 4 == 0:
            candidates.append(section)

    def thumb_handler(address):
        return address & 1 and any(lo <= address - 1 <= hi - 2 for lo, hi in executable)

    reset = elf["e_entry"] & ~1
    matches = []
    for section in candidates:
        words = struct.unpack_from("<16I", section.data())
        # Check the SRAM range. The architecture masks the bottom SP bits
        # on load; some release payloads even encode the inclusive SRAM end.
        if not 0x10000000 <= words[0] <= 0x40000000:
            continue
        if words[1] != (reset | 1) or not all(thumb_handler(words[i]) for i in (1, 2, 3)):
            continue
        if words[3] == words[1] or not all(v == 0 or thumb_handler(v) for v in words[2:]):
            continue
        # Reserved vectors are often zero or point at the default fault handler.
        if any(words[i] not in (0, words[2], words[3]) for i in (8, 9, 10, 13)):
            continue
        if sum(bool(v) for v in words[2:]) >= 4:
            matches.append({v - 1 for v in words[1:] if v})
    return matches[0] if len(matches) == 1 else set()
