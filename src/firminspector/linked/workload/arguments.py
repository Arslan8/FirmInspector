"""Map linked AAPCS word positions to source formals of address-matched C definitions."""
from elftools.elf.elffile import ELFFile

from ..catalog import api, type_bytes, wait_operand
from ..freertos.caller_facts import call_arguments


_QUALIFIERS = {"DW_TAG_typedef", "DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type"}
# These APIs can be built with a timeout type wider than one Thumb register.
_CONFIGURABLE = {"zephyr", "freertos", "nuttx"}


def _type_layout(die, *, allow_wrapper=False):
    while die is not None and die.tag in _QUALIFIERS:
        die = die.get_DIE_from_attribute("DW_AT_type") if "DW_AT_type" in die.attributes else None
    if die is None:
        return None
    if die.tag == "DW_TAG_pointer_type":
        return 4, 4
    size = die.attributes.get("DW_AT_byte_size")
    if size is None or size.value not in (1, 2, 4, 8):
        return None
    if die.tag == "DW_TAG_structure_type" and allow_wrapper:
        members = [child for child in die.iter_children() if child.tag == "DW_TAG_member"]
        if len(members) != 1 or "DW_AT_type" not in members[0].attributes:
            return None
        member = members[0]
        offset = member.attributes.get("DW_AT_data_member_location")
        if not offset or offset.value != 0 or "DW_AT_bit_size" in member.attributes:
            return None
        layout = _type_layout(member.get_DIE_from_attribute("DW_AT_type"))
        if layout is None or layout[0] != size.value:
            return None
    elif die.tag not in ("DW_TAG_base_type", "DW_TAG_enumeration_type"):
        return None
    elif die.tag == "DW_TAG_base_type":
        encoding = die.attributes.get("DW_AT_encoding")
        if not encoding or encoding.value not in (2, 5, 6, 7, 8):
            return None
    alignment = die.attributes.get("DW_AT_alignment")
    return size.value, alignment.value if alignment else size.value


def word_layout(parameters):
    """``{C parameter index: (first AAPCS word, bytes)}`` for parameters given in C order.

    Each item is ``(bytes, alignment)``, a bare size (aligned to itself, as the
    catalog's 4- and 8-byte classes are), or None for a parameter whose type
    cannot be placed. The walk stops there, and at an unsupported alignment,
    because every later position depends on it. An 8-byte-aligned parameter
    starts on an even word. Word w < 4 is ``r<w>``; any other is
    ``[sp+4*(w-4)]``. For integer, pointer and one-member wrapper types this is
    AAPCS C.3-C.5: doublewords never split, and nothing back-fills a register
    once the stack is in use.
    """
    layouts = {}
    word = 0
    for index, layout in enumerate(parameters):
        if layout is None:
            break
        size, alignment = layout if isinstance(layout, tuple) else (layout, layout)
        if alignment not in (1, 2, 4, 8):
            break
        if alignment == 8 and word % 2:
            word += 1
        layouts[index] = word, size
        word += (size + 3) // 4
    return layouts


def _type_names(die):
    names = set()
    while die is not None and die.tag in _QUALIFIERS:
        if die.tag == "DW_TAG_typedef" and "DW_AT_name" in die.attributes:
            names.add(die.attributes["DW_AT_name"].value.decode(errors="replace"))
        die = die.get_DIE_from_attribute("DW_AT_type") if "DW_AT_type" in die.attributes else None
    return names


def _parameters(die, wait_index, kernel):
    # An aggregate return can consume r0 as a hidden result pointer.
    if "DW_AT_type" in die.attributes and _type_layout(die.get_DIE_from_attribute("DW_AT_type")) is None:
        return {}
    convention = die.attributes.get("DW_AT_calling_convention")
    if convention and convention.value != 1:
        return {}

    def layouts():
        params = (child for child in die.iter_children() if child.tag == "DW_TAG_formal_parameter")
        for index, param in enumerate(params):
            if "DW_AT_type" not in param.attributes or "DW_AT_artificial" in param.attributes:
                break
            kind = param.get_DIE_from_attribute("DW_AT_type")
            # A one-member wrapper is placed like its member when a TYPE row names it (k_timeout_t).
            wrapper = (index == wait_index and kernel == "zephyr"
                       or any(type_bytes(kernel, name) is not None for name in _type_names(kind)))
            layout = _type_layout(kind, allow_wrapper=wrapper)
            yield layout  # None stops the walk: later positions depend on an unknown type.
            if layout is None:
                break

    return word_layout(layouts())


def _fallback(kernel, name, index):
    """The wait operand's catalog position without debug types, or None when a width is configurable."""
    params = api(kernel, name)
    if params is None:
        return index, 4
    if index >= len(params) or any(param.cls not in ("p", "w") for param in params[:index + 1]):
        return None
    return index, 4


def parameter_layouts(image, profile, symbols):
    names = {s.name: wait_operand(profile.name, s.name) for s in profile.services if s.name in symbols}
    if not names:
        return {}
    definitions = {}
    with image.symbol_path.open("rb") as source:
        elf = ELFFile(source)
        if getattr(image, "use_dwarf", True) and elf.has_dwarf_info(strict=True):
            dwarf = elf.get_dwarf_info(relocate_dwarf_sections=False)
            for unit in dwarf.iter_CUs():
                for die in unit.iter_DIEs():
                    if die.tag != "DW_TAG_subprogram":
                        continue
                    # GCC -O2 describes an out-of-line copy of a function it also
                    # inlines by a concrete DIE with the address, whose name,
                    # prototype and parameter types are on its abstract origin.
                    # Catalog train 2: the six direct-services kernels only.
                    origin = (die.get_DIE_from_attribute("DW_AT_abstract_origin")
                              if "DW_AT_abstract_origin" in die.attributes and profile.name != "freertos"
                              else die)
                    attr = origin.attributes.get("DW_AT_name")
                    addr = die.attributes.get("DW_AT_low_pc")
                    if attr is None or addr is None:
                        continue
                    name = attr.value.decode(errors="replace")
                    if name in names and addr.value & ~1 == symbols[name][0]:
                        definitions.setdefault(name, []).append(_parameters(origin, names[name], profile.name))
    layouts = {name: rows[0] for name, rows in definitions.items() if len(rows) == 1}
    # Only the fixed one-word wait operands have a catalog ABI when debug types are unavailable.
    if profile.name not in _CONFIGURABLE:
        for name, index in names.items():
            if index is not None and name not in definitions and (slot := _fallback(profile.name, name, index)):
                layouts[name] = {index: slot}
    return layouts


def source_constants(words, layout):
    constants = {}
    for index, (slot, size) in layout.items():
        if slot not in words or (size == 8 and slot + 1 not in words):
            continue
        value = words[slot]
        if size == 8:
            value |= words[slot + 1] << 32
        constants[index] = value & ((1 << (8 * size)) - 1)
    return constants


def argument_words(image, pc, functions, *, immutable_literals, aapcs_calls, stack_arguments,
                   referenced_indirect_targets=False):
    known = call_arguments(image, pc, immutable_literals=immutable_literals,
                           aapcs_calls=aapcs_calls, functions=functions,
                           referenced_indirect_targets=referenced_indirect_targets)
    words = {int(key[1:]): value for key, value in known.items() if key.startswith("r")}
    if stack_arguments:
        words.update({4 + int(key[4:-1]) // 4: value for key, value in known.items() if key.startswith("[sp+")})
    return words
