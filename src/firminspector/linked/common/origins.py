"""Optional provenance supplied by a producer of transformed machine code."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FunctionOrigin:
    """Provenance of one linked function, identified by its ELF name and start.

    Addresses are instruction addresses without the Thumb state bit. A "copy"
    retains its original function's semantics; an "adapter" stands for the
    original at its call boundary. Other kinds describe newly emitted code.
    instruction_map pairs original PCs with copied PCs. inlined records the
    original call site, callee PC, and tail-call flag. entries lists interior
    entry PCs in the copy. Each producer decodes its own metadata into records.
    """

    name: str
    start: int
    kind: str
    original: int | None = None
    instruction_map: tuple[tuple[int, int], ...] = ()
    inlined: tuple[tuple[int, int, bool], ...] = ()
    entries: tuple[int, ...] = ()
