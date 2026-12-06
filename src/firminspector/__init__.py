"""Static firmware inspection independent of a compiler or emulator."""

__version__ = "0.4.2"


def inspect_firmware(elf_path, *, use_dwarf=True, signature_packs=()):
    from .inspection import inspect
    return inspect(elf_path, use_dwarf=use_dwarf, signature_packs=signature_packs)
