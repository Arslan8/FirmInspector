"""Kernel identity, services, API operand positions and prototypes shared with the LLVM plugin.

Three row files live beside this module. They share one strict format, so that
the C preprocessor can include them as X-macros and Python can read them
with one regular expression:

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
kernel, and a kernel has at most one ``RTOS`` row. ``SERVICES`` lists the
kernel services of one subsystem. A symbol appears in at most one ``SERVICES``
row of a kernel, and only once in it; a second row would make the call an
``ambiguous_service_alias``, so loading refuses it. By convention (see
``docs/catalog/README.md``) a task creator with an ``ENTRY`` row is not a
service, and neither is a function that runs application code as its job.
Subsystem names are labels, and no analysis branches on them.

``operands.def`` (included by ``Catalog.cpp`` with ``ENTRY`` and ``WAIT``
defined)::

    ENTRY(kernel, symbol, index)
    WAIT(kernel, symbol, index)

``index`` is a 0-based C parameter index, written in decimal: the task entry
function of a task creation call (``ENTRY``), or a timeout that never blocks
when it is zero (``WAIT``). A ``(kind, kernel, symbol)`` appears once, because
the plugin's if-chains read the first row and a Python dict the last. The
parameter's AAPCS position is a separate question, answered by DWARF or by the
``API`` rows below.

``apis.def`` (kernel facts; included by ``Catalog.cpp`` once per row kind,
with ``API``, ``TYPE`` and ``LAYER`` defined and the other two empty)::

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
size holds.

``LAYER`` says that ``outer`` reaches ``inner`` by a direct BL or B (``call``),
or by ``svc 0`` with ``inner``'s address in r12 (r7 on v6-M) (``trap``). ``%``
stands for the same text on both sides, and a pattern resolves only to pairs
each of whose symbols is a catalog service or has an ``API`` row. A row has no
direction of its own; a consumer picks one by where its starting symbol sits:

- inward, from ``outer``: ``inner`` is a callee, keyed only on the words proven
  at its call; nothing is promised about positions;
- outward, from ``inner``: ``outer`` is a wrapper, which helps only if it passes
  its leading parameters to ``inner`` in the same positions.

The evidence document says, for every pair a row resolves to, whether ``outer``
forwards its leading parameters that way. Every pair of a ``%`` row does, and
no pair that does not lies on an outward path from a catalog service. Because a
consumer proves ``inner``'s words again at the call, following a pair the wrong
way can only miss. A ``(kernel, kind, outer, inner)`` row appears once. Every
row is true at the kernel version named in the evidence document,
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
    """One ``LAYER`` row: ``kind`` is ``call`` or ``trap``; ``outer`` and ``inner`` may hold one ``%``.

    It has no direction: see the module docstring for inward and outward use.
    """
    kind: str
    outer: str
    inner: str


def _parse(text, filename):
    for line in text.splitlines():
        match = _ROW.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid {filename} row: {line}")
        yield match.groups()


def _quoted(text, line):
    if len(text) < 2 or text[0] != '"' or text[-1] != '"' or '"' in text[1:-1]:
        raise ValueError(f"Invalid fact row, expected one quoted string: {line}")
    return text[1:-1]


def parse_facts(text, filename="staged.def"):
    """``(apis, types, layers)`` of ``API``/``TYPE``/``LAYER`` rows in the strict format.

    ``apis`` maps ``(kernel, symbol)`` to a tuple of :class:`Param`, ``types``
    maps ``(kernel, type)`` to its default size in bytes, and ``layers`` maps a
    kernel to its :class:`Layer` rows in row order. A row of another kind, a
    malformed row or a repeated ``API``, ``TYPE`` or ``LAYER`` row raises
    ``ValueError``.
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
            layer = Layer(first, *pair)
            if layer in layers.get(kernel, ()):
                raise ValueError(f"Repeated LAYER row: {line}")
            layers.setdefault(kernel, []).append(layer)
        else:
            raise ValueError(f"Invalid fact row kind {kind}: {line}")
    return apis, types, {kernel: tuple(rows) for kernel, rows in layers.items()}


def parse_profiles(text, filename="services.def"):
    """The :class:`Profile` of each kernel in ``RTOS``/``SERVICES`` text, in first-row order.

    A malformed row, a second ``RTOS`` row for a kernel, or a symbol in two
    ``SERVICES`` rows (or twice in one) of a kernel raises ``ValueError``, so
    Python and the plugin's X-macro expansion cannot read different tables.
    """
    anchors, services, seen = {}, {}, set()
    for kind, kernel, first, rest in _parse(text, filename):
        line = f"{kind}({kernel}, {first}, {rest})"
        if kind == "RTOS":
            names = (first, *rest.split(", "))
            if kernel in anchors or len(names) != 3 or not all(re.fullmatch(r"\w+", name) for name in names):
                raise ValueError(f"Invalid or repeated RTOS row: {line}")
            anchors[kernel] = names
        elif kind == "SERVICES":
            names = _quoted(rest, line).split(" ")
            for name in names:
                if not _NAME.fullmatch(name) or (kernel, name) in seen:
                    raise ValueError(f"Invalid or repeated service {name!r}: {line}")
                seen.add((kernel, name))
            services.setdefault(kernel, []).extend(Service(first, name) for name in names)
        else:
            raise ValueError(f"Invalid {filename} row kind {kind}: {line}")
    return tuple(Profile(kernel, anchors.get(kernel, ()), tuple(items)) for kernel, items in services.items())


def parse_operands(text, filename="operands.def"):
    """``{(kind, kernel, symbol): index}`` of ``ENTRY``/``WAIT`` text.

    An unknown kind, an index that is not a decimal integer, or a repeated
    ``(kind, kernel, symbol)`` raises ``ValueError``. The plugin's if-chains
    return the first row and a dict keeps the last, so a repeat must never load.
    """
    operands = {}
    for kind, kernel, symbol, index in _parse(text, filename):
        line = f"{kind}({kernel}, {symbol}, {index})"
        if kind not in ("ENTRY", "WAIT") or not re.fullmatch(r"0|[1-9][0-9]*", index):
            raise ValueError(f"Invalid {filename} row: {line}")
        if (kind, kernel, symbol) in operands:
            raise ValueError(f"Repeated {filename} row: {line}")
        operands[kind, kernel, symbol] = int(index)
    return operands


def _text(filename):
    return files(__package__).joinpath(filename).read_text(encoding="utf-8")


def _facts():
    apis, types, layers = parse_facts(_text("apis.def"), "apis.def")
    for (kernel, symbol), params in apis.items():
        for param in params:
            if param.cls not in _FIXED and (kernel, param.cls) not in types:
                raise ValueError(f"API({kernel}, {symbol}) class {param.cls} has no TYPE row")
    return apis, types, layers


PROFILES = parse_profiles(_text("services.def"))
_OPERANDS = parse_operands(_text("operands.def"))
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
