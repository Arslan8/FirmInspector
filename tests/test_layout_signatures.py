from hashlib import sha256

import pytest

from firminspector.layout_signatures import matches_layout, stable_bytes, validate_layout


def bl(offset, target):
    # Encode a forward Thumb BL with zero high immediate bits.
    low = (target - (offset + 4)) >> 1
    return bytes.fromhex("00f0") + (0xf800 | low).to_bytes(2, "little")


def test_layout_operand_and_shared_allocator():
    raw = bytearray(b"\x00\xbf" * 30)
    raw[2:4] = bytes.fromhex("5020")  # MOVS r0, #80
    raw[8:12], raw[32:36] = bl(8, 48), bl(32, 48)
    pattern = dict(size=len(raw), holes=[8, 32], variable_bits=[(2, 255)], call_groups=[0, 0])
    pattern["sha256"] = sha256(stable_bytes(raw, pattern["holes"], pattern["variable_bits"])).hexdigest()
    validate_layout(pattern)
    raw[2] = 92
    assert matches_layout(pattern, raw, 0, [(0, raw)])
    raw[3] ^= 1  # The register stays part of the fingerprint.
    assert not matches_layout(pattern, raw, 0, [(0, raw)])
    raw[3] ^= 1
    raw[32:36] = bl(32, 52)
    assert not matches_layout(pattern, raw, 0, [(0, raw)])
    raw[32:36] = bl(32, 48)
    raw[8:12] = bytes.fromhex("00bf00bf")  # A relocation site must decode as a call.
    assert not matches_layout(pattern, raw, 0, [(0, raw)])
    with pytest.raises(ValueError):
        validate_layout(dict(pattern, variable_bits=[(8, 255)]))
