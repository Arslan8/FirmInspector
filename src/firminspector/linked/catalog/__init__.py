"""Kernel identity, services, API operand positions and prototypes shared with the LLVM plugin.

Three row files live beside this module. They share one strict format, so that
the C preprocessor can include them as X-macros and :func:`_rows` can read
them with one regular expression:

- one row per line, with no comments and no blank lines;
- every line is ``KIND(kernel, first, rest)`` and must match
  ``(\\w+)\\((\\w+),\\s*(\\w+),\\s*(.+)\\)`` in full (``re.fullmatch``);
- a list or a text is one double-quoted string with no quote inside it, and
  list items are separated by single spaces.

``services.def`` (included by the LLVM plugin's ``Detection.cpp`` and
``Catalog.cpp`` with ``RTOS`` and ``SERVICES`` defined)::

    RTOS(kernel, anchor, anchor, anchor)
    SERVICES(kernel, subsystem, "symbol symbol ...")

``RTOS`` names exactly three linked functions that together identify the
kernel. ``SERVICES`` lists the kernel services of one subsystem. A symbol
appears in at most one ``SERVICES`` row of a kernel; a second row would make
the call an ``ambiguous_service_alias``. A task creator with an ``ENTRY`` row
is not a service. Subsystem names are labels, and no
analysis branches on them.

``operands.def`` (included by ``Catalog.cpp`` with ``ENTRY`` and ``WAIT``
defined)::

    ENTRY(kernel, symbol, index)
    WAIT(kernel, symbol, index)

``index`` is a 0-based C parameter index: the task entry function of a task
creation call (``ENTRY``), or a timeout that never blocks when it is zero
(``WAIT``). The parameter's AAPCS position is a separate question, answered by
DWARF or by the ``API`` rows below.

``apis.def`` (kernel facts; not included by the plugin's ``Catalog.cpp``)::

    API(kernel, symbol, "name:class name:class ...")
    TYPE(kernel, type, bytes, "condition")
    LAYER(kernel, call|trap, "outer inner")

``API`` lists a function's parameters in C order; a function with none has
``""``. A class is ``p`` (a pointer), ``w`` (an integer or enumeration that
fits one 32-bit word), ``d`` (a 64-bit integer), or the name of a ``TYPE`` row
of the same kernel. Variadic functions, functions that return an aggregate
through a hidden pointer, and functions taking any other aggregate by value
have no ``API`` row. ``TYPE`` gives the default size in bytes of a type whose
width a kernel configuration selects, with the condition under which that
size holds. ``LAYER`` says that ``outer`` reaches ``inner`` by a direct BL or
B (``call``), or by ``svc 0`` with ``inner``'s address in r12 (r7 on v6-M)
(``trap``), passing its leading parameters in the same positions. ``%`` stands
for the same text on both sides, and a pattern resolves only to pairs whose
symbols are both catalog services or both have an ``API`` row. Every row is
true at the kernel version named in the evidence document,
``docs/catalog/apis-evidence.md``.

:func:`parse_facts` reads ``API``/``TYPE``/``LAYER`` text in the same format,
for staged rows that are later moved here unchanged.
"""

from dataclasses import dataclass
from importlib.resources import files
import re

_ROW = re.compile(r'(\w+)\((\w+),\s*(\w+),\s*(.+)\)')
_NAME = re.compile(r'[A-Za-z_]\w*')
_FIXED = {"p": 4, "w": 4, "d": 8}


@dataclass(frozen=True)
class Service:
    subsystem: str
    name: str


@dataclass(frozen=True)
class Profile:
    name: str
    anchors: tuple[str, ...]
    services: tuple[Service, ...]


@dataclass(frozen=True)
class Param:
    """One C parameter of an ``API`` row: its name and class (``p``, ``w``, ``d`` or a ``TYPE`` name)."""
    name: str
    cls: str


@dataclass(frozen=True)
class Layer:
    """One ``LAYER`` row: ``kind`` is ``call`` or ``trap``; ``outer`` and ``inner`` may hold one ``%``."""
    kind: str
    outer: str
    inner: str


def _parse(text, filename):
    for line in text.splitlines():
        match = _ROW.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid {filename} row: {line}")
        yield match.groups()


def _rows(filename):
    yield from _parse(files(__package__).joinpath(filename).read_text(encoding="utf-8"), filename)


def _quoted(text, line):
    if len(text) < 2 or text[0] != '"' or text[-1] != '"' or '"' in text[1:-1]:
        raise ValueError(f"Invalid fact row, expected one quoted string: {line}")
    return text[1:-1]


def parse_facts(text, filename="staged.def"):
    """``(apis, types, layers)`` of ``API``/``TYPE``/``LAYER`` rows in the strict format.

    ``apis`` maps ``(kernel, symbol)`` to a tuple of :class:`Param`, ``types``
    maps ``(kernel, type)`` to its default size in bytes, and ``layers`` maps a
    kernel to its :class:`Layer` rows in row order. A row of another kind, a
    malformed row or a repeated ``API``/``TYPE`` raises ``ValueError``.
    """
    apis, types, layers = {}, {}, {}
    for kind, kernel, first, rest in _parse(text, filename):
        line = f"{kind}({kernel}, {first}, {rest})"
        if kind == "API":
            items = _quoted(rest, line)
            params = []
            for item in items.split(" ") if items else ():
                name, colon, cls = item.partition(":")
                if not colon or not _NAME.fullmatch(name) or not _NAME.fullmatch(cls):
                    raise ValueError(f"Invalid API parameter {item!r}: {line}")
                params.append(Param(name, cls))
            if len({param.name for param in params}) != len(params) or (kernel, first) in apis:
                raise ValueError(f"Repeated API row or parameter name: {line}")
            apis[kernel, first] = tuple(params)
        elif kind == "TYPE":
            match = re.fullmatch(r'([1-9][0-9]*),\s*("[^"]*")', rest)
            if not match or (kernel, first) in types or first in _FIXED:
                raise ValueError(f"Invalid TYPE row: {line}")
            types[kernel, first] = int(match.group(1))
        elif kind == "LAYER":
            pair = _quoted(rest, line).split(" ")
            if (first not in ("call", "trap") or len(pair) != 2
                    or pair[0].count("%") != pair[1].count("%") or pair[0].count("%") > 1
                    or not all(re.fullmatch(r"[A-Za-z0-9_%]+", side) for side in pair)):
                raise ValueError(f"Invalid LAYER row: {line}")
            layers.setdefault(kernel, []).append(Layer(first, *pair))
        else:
            raise ValueError(f"Invalid fact row kind {kind}: {line}")
    return apis, types, {kernel: tuple(rows) for kernel, rows in layers.items()}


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


def _facts():
    apis, types, layers = parse_facts(files(__package__).joinpath("apis.def").read_text(encoding="utf-8"),
                                      "apis.def")
    for (kernel, symbol), params in apis.items():
        for param in params:
            if param.cls not in _FIXED and (kernel, param.cls) not in types:
                raise ValueError(f"API({kernel}, {symbol}) class {param.cls} has no TYPE row")
    return apis, types, layers


PROFILES = _profiles()
_OPERANDS = {(kind, kernel, service): int(index) for kind, kernel, service, index in _rows("operands.def")}
_APIS, _TYPES, _LAYERS = _facts()


def wait_operand(kernel: str, service: str) -> int | None:
    return _OPERANDS.get(("WAIT", kernel, service))


def entry_operand(kernel: str, service: str) -> int | None:
    return _OPERANDS.get(("ENTRY", kernel, service))


def api(kernel: str, symbol: str) -> tuple[Param, ...] | None:
    """The parameters of ``symbol`` in C order, from its ``API`` row, or None."""
    return _APIS.get((kernel, symbol))


def type_bytes(kernel: str, name: str) -> int | None:
    """The default size in bytes of the configurable type ``name``, from its ``TYPE`` row, or None."""
    return _TYPES.get((kernel, name))


def layers(kernel: str) -> tuple[Layer, ...]:
    """Every ``LAYER`` row of ``kernel``, in row order."""
    return _LAYERS.get(kernel, ())
