import struct

from firminspector.cortexm_vectors import reset_vectors


class Flash(dict):
    def __init__(self, words):
        self.raw = struct.pack("<16I", *words) + bytes(128)
        super().__init__(sh_type="SHT_PROGBITS", sh_flags=6, sh_addr=0x8000, sh_size=len(self.raw))

    def data(self):
        return self.raw


class Elf(dict):
    def __init__(self, words):
        super().__init__(e_entry=0x8041)
        self.flash = Flash(words)

    def iter_sections(self):
        return iter([self.flash])


def test_machine_inference_requires_consistent_reset_and_exception_vectors():
    words = [0x20005000, 0x8041, 0x8061, 0x8061, 0, 0, 0, 0, 0, 0, 0, 0x8071, 0, 0, 0x8091, 0]
    assert reset_vectors(Elf(words)) == {0x8040, 0x8060, 0x8070, 0x8090}
    for slot, bad in ((0, 0), (1, 0x8051), (3, 0x8060), (11, 0xF001), (13, 0x8081)):
        mutated = words.copy()
        mutated[slot] = bad
        assert not reset_vectors(Elf(mutated))
