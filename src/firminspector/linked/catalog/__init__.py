"""Kernel identity, services and API operand positions shared with the LLVM plugin."""

from dataclasses import dataclass
from importlib.resources import files
import re


@dataclass(frozen=True)
class Service:
    subsystem: str
    name: str


@dataclass(frozen=True)
class Profile:
    name: str
    anchors: tuple[str, ...]
    services: tuple[Service, ...]


def _rows(filename):
    resource = files(__package__).joinpath(filename)
    for line in resource.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r'(\w+)\((\w+),\s*(\w+),\s*(.+)\)', line)
        if not match:
            raise ValueError(f"Invalid {filename} row: {line}")
        yield match.groups()


def _profiles():
    anchors = {}
    services = {}
    for kind, kernel, first, rest in _rows("services.def"):
        if kind == "RTOS":
            anchors[kernel] = (first, *rest.split(", "))
        elif kind == "SERVICES" and rest.startswith('"') and rest.endswith('"'):
            services.setdefault(kernel, []).extend(Service(first, name) for name in rest[1:-1].split())
        else:
            raise ValueError(f"Invalid catalog entry for {kernel}: {kind}")
    return tuple(Profile(kernel, anchors.get(kernel, ()), tuple(items)) for kernel, items in services.items())


PROFILES = _profiles()
_OPERANDS = {(kind, kernel, service): int(index) for kind, kernel, service, index in _rows("operands.def")}


def wait_operand(kernel: str, service: str) -> int | None:
    return _OPERANDS.get(("WAIT", kernel, service))


def entry_operand(kernel: str, service: str) -> int | None:
    return _OPERANDS.get(("ENTRY", kernel, service))
