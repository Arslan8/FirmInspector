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

``operands.def`` (included by ``Catalog.cpp`` with ``ENTRY``, ``WAIT`` and
``TIMEOUT`` defined)::

    ENTRY(kernel, symbol, index)
    WAIT(kernel, symbol, index)
    TIMEOUT(kernel, symbol, index)

``index`` is a 0-based C parameter index, written in decimal: the task entry
function of a task creation call (``ENTRY``), a timeout that never blocks when
it is zero (``WAIT``), or the timeout of a blocking service that zero does not
turn into a poll (``TIMEOUT``): with zero the call still blocks, at least until
the next tick, or zero is not a valid value, or the timeout bounds something
other than the caller's wait. FirmInspector's workload classifies only
``WAIT`` operands (``no_wait`` when zero); a ``TIMEOUT`` row is a fact for
consumers that need every timeout of a service, such as FirmBOLT's coverage
check, and is never read as ``no_wait``. A ``(kind, kernel, symbol)`` appears
once, because the plugin's if-chains read the first row and a Python dict the
last, and a symbol has at most one of ``WAIT`` and ``TIMEOUT``. The
parameter's AAPCS position is a separate question, answered by DWARF or by the
``API`` rows below.

``apis.def`` (kernel facts; included by ``Catalog.cpp`` once per row kind,
with ``API``, ``TYPE`` and ``LAYER`` defined and the other two empty)::

    API(kernel, symbol, "name:class name:class ...")
    TYPE(kernel, type, bytes, "condition")
    LAYER(kernel, call|trap|inward, "outer inner")

``API`` lists a function's parameters in C order; a function with none has
``""``. A class is ``p`` (a pointer), ``w`` (an integer or enumeration that
fits one 32-bit word), ``d`` (a 64-bit integer), or the name of a ``TYPE`` row
of the same kernel. Variadic functions, functions that return an aggregate
through a hidden pointer, and functions taking any other aggregate by value
have no ``API`` row. ``TYPE`` gives the default size in bytes of a type whose
width a kernel configuration selects, with the condition under which that
size holds.

``LAYER`` says that ``outer`` reaches ``inner`` by a direct BL or B (``call``
and ``inward``), or by ``svc 0`` with ``inner``'s address in r12 (r7 on v6-M)
(``trap``). ``%`` stands for the same text on both sides, and a pattern
resolves only to pairs each of whose symbols is a catalog service or has an
``API`` row. A ``call`` or ``trap`` row has no direction of its own; a consumer
picks one by where its starting symbol sits:

- inward, from ``outer``: ``inner`` is a callee, keyed only on the words proven
  at its call; nothing is promised about positions;
- outward, from ``inner``: ``outer`` is a wrapper, which helps only if it passes
  its leading parameters to ``inner`` in the same positions.

An ``inward`` row is a call that a consumer follows only inward, from
``outer`` to its callee ``inner``, and never outward: ``outer`` moves a
parameter that ``inner``'s callers would bind (ChibiOS ``chMBFetchTimeoutS``
passes its timeout to ``chThdEnqueueTimeoutS`` one register lower), or it
passes a value of its own in a position that ``inner``'s callers bind (RT-Thread
``rt_mb_send`` calls ``rt_mb_send_wait`` with a zero timeout it does not take).
Its ``inner`` may be a catalog service that rules start from, since no outward
walk from ``inner`` reaches ``outer``. An ``inward`` row names no ``%``, and the
same pair is not also a ``call`` row.

The evidence document says, for every pair a row resolves to, whether ``outer``
forwards its leading parameters that way. Every pair of a ``%`` row does, every
pair of a ``trap`` row does, and no ``call`` pair that does not lies on an
outward path from a catalog service. Because a consumer proves ``inner``'s
words again at the call, following a pair the wrong way can only miss. A
``(kernel, kind, outer, inner)`` row appears once. Every row is true at the
kernel version named in the evidence document,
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
    """One ``LAYER`` row: ``kind`` is ``call``, ``trap`` or ``inward``; ``outer`` and ``inner`` may hold one ``%``.

    A ``call`` or ``trap`` row has no direction; an ``inward`` row is a call
    followed only from ``outer`` to ``inner``: see the module docstring.
    """
    kind: str
    outer: str
    inner: str

    @property
    def edge(self):
        """How ``outer`` reaches ``inner``: ``call`` (BL or B, also for an ``inward`` row) or ``trap``."""
        return "trap" if self.kind == "trap" else "call"

    @property
    def outward(self):
        """Whether a consumer may follow the row outward, from ``inner`` to the wrapper ``outer``."""
        return self.kind != "inward"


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
            if (first not in ("call", "trap", "inward") or len(pair) != 2
                    or pair[0].count("%") != pair[1].count("%") or pair[0].count("%") > 1
                    or (first == "inward" and "%" in pair[0])
                    or not all(re.fullmatch(r"[A-Za-z0-9_%]+", side) for side in pair)):
                raise ValueError(f"Invalid LAYER row: {line}")
            layer = Layer(first, *pair)
            other = Layer({"call": "inward", "inward": "call"}.get(first, first), *pair)
            if layer in layers.get(kernel, ()) or (other != layer and other in layers.get(kernel, ())):
                raise ValueError(f"Repeated LAYER row (an inward row repeats its call row too): {line}")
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
    """``{(kind, kernel, symbol): index}`` of ``ENTRY``/``WAIT``/``TIMEOUT`` text.

    An unknown kind, an index that is not a decimal integer, a repeated
    ``(kind, kernel, symbol)``, or a symbol with both a ``WAIT`` and a
    ``TIMEOUT`` row raises ``ValueError``. The plugin's if-chains return the
    first row and a dict keeps the last, so a repeat must never load.
    """
    operands = {}
    for kind, kernel, symbol, index in _parse(text, filename):
        line = f"{kind}({kernel}, {symbol}, {index})"
        if kind not in ("ENTRY", "WAIT", "TIMEOUT") or not re.fullmatch(r"0|[1-9][0-9]*", index):
            raise ValueError(f"Invalid {filename} row: {line}")
        if (kind, kernel, symbol) in operands:
            raise ValueError(f"Repeated {filename} row: {line}")
        other = {"WAIT": "TIMEOUT", "TIMEOUT": "WAIT"}.get(kind)
        if other and (other, kernel, symbol) in operands:
            raise ValueError(f"{filename}: {symbol} has both a WAIT and a TIMEOUT row: {line}")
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


def timeout_operand(kernel: str, service: str) -> int | None:
    """The ``TIMEOUT`` operand of ``service``: a timeout at which zero still blocks or is invalid, or None.

    It is never a ``WAIT`` operand, and FirmInspector's workload does not classify it.
    """
    return _OPERANDS.get(("TIMEOUT", kernel, service))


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
