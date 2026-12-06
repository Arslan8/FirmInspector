"""Decode linked Thumb branch targets."""
import struct


def decode_bl(site: int, data: bytes) -> int:
    if len(data) != 4 or site & 1:
        raise ValueError("expected aligned four-byte Thumb BL")
    a, b = struct.unpack("<HH", data)
    if a & 0xf800 != 0xf000 or b & 0xd000 != 0xd000:
        raise ValueError(f"expected Thumb BL at {site:#x}")
    s = a >> 10 & 1
    disp = ((s << 24) | ((1 ^ s ^ (b >> 13 & 1)) << 23)
            | ((1 ^ s ^ (b >> 11 & 1)) << 22) | ((a & 1023) << 12) | ((b & 2047) << 1))
    return site + 4 + disp - (s << 25)
