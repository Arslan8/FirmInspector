"""Result of checking a concrete kernel ABI in a linked image."""
from dataclasses import dataclass


@dataclass(frozen=True)
class KernelMatch:
    mode: str
    anchors: tuple[str, ...]
