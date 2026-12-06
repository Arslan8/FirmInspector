"""Whole-function fingerprints parameterized by SDK structure-layout operands."""
from hashlib import sha256


def stable_bytes(raw, holes, variable_bits):
    buf = bytearray(raw)
    for offset in holes:
        buf[offset:offset + 4] = bytes(4)
    for offset, bits in variable_bits:
        buf[offset] &= 255 ^ bits
    return buf


def call_target(raw, offset, pc):
    """Decode the two halfwords of a Thumb BL, preserving its actual target."""
    high = int.from_bytes(raw[offset:offset + 2], "little")
    low = int.from_bytes(raw[offset + 2:offset + 4], "little")
    if high & 0xf800 != 0xf000 or low & 0xd000 != 0xd000:
        return None
    sign = (high >> 10) & 1
    i1 = 1 ^ sign ^ ((low >> 13) & 1)
    i2 = 1 ^ sign ^ ((low >> 11) & 1)
    displacement = (sign << 24 | i1 << 23 | i2 << 22 |
                    (high & 0x3ff) << 12 | (low & 0x7ff) << 1)
    if sign:
        displacement -= 1 << 25
    return pc + offset + 4 + displacement


def validate_layout(p):
    holes = p["holes"]
    changed = p["variable_bits"]
    groups = p["call_groups"]
    size = p["size"]
    fixed_bits = (size - 4 * len(holes)) * 8
    if (not holes or len(holes) != len(groups) or holes != sorted(set(holes))
            or any(i % 2 or n - i < 4 for i, n in zip(holes, [*holes[1:], size]))
            or not all(isinstance(group, int) and group >= 0 for group in groups)):
        raise ValueError("invalid layout signature calls")
    touched = {i for off in holes for i in range(off, off + 4)}
    for offset, bits in changed:
        if not 0 <= offset < size or not 0 < bits < 256 or offset in touched:
            raise ValueError("invalid layout signature operand bits")
        fixed_bits -= bits.bit_count()
        touched.add(offset)
    if fixed_bits < 32 * 8:
        raise ValueError("layout signature needs at least 32 invariant bytes")


def matches_layout(p, raw, start, sections):
    body = stable_bytes(raw, p["holes"], p["variable_bits"])
    if sha256(body).hexdigest() != p["sha256"]:
        return False
    # Preserve the reference call graph's equality partition. In particular,
    # an xTaskCreate implementation using the same allocator for its two
    # allocations must call the same linked address twice.
    callees = {}
    for off, group in zip(p["holes"], p["call_groups"]):
        target = call_target(raw, off, start)
        if target is None or not any(base <= target < base + len(data) for base, data in sections):
            return False
        if group in callees and callees[group] != target:
            return False
        callees[group] = target
    return len(set(callees.values())) == len(callees)
