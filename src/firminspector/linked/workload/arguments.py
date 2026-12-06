"""Map linked AAPCS word positions to source formals of address-matched C definitions."""
from elftools.elf.elffile import ELFFile

from ..catalog import wait_operand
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


def _parameters(die, wait_index, kernel):
    # An aggregate return can consume r0 as a hidden result pointer.
    if "DW_AT_type" in die.attributes and _type_layout(die.get_DIE_from_attribute("DW_AT_type")) is None:
        return {}
    convention = die.attributes.get("DW_AT_calling_convention")
    if convention and convention.value != 1:
        return {}
    layouts = {}
    word = 0
    params = (child for child in die.iter_children() if child.tag == "DW_TAG_formal_parameter")
    for index, param in enumerate(params):
        if "DW_AT_type" not in param.attributes or "DW_AT_artificial" in param.attributes:
            break
        is_timeout = index == wait_index and kernel == "zephyr"
        layout = _type_layout(param.get_DIE_from_attribute("DW_AT_type"), allow_wrapper=is_timeout)
        if layout is None:
            break  # The placement of subsequent arguments now depends on an unknown type.
        size, alignment = layout
        if alignment not in (1, 2, 4, 8):
            break
        if alignment == 8 and word % 2:
            word += 1
        layouts[index] = word, size
        word += (size + 3) // 4
    return layouts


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
                    attr = die.attributes.get("DW_AT_name")
                    addr = die.attributes.get("DW_AT_low_pc")
                    if attr is None or addr is None:
                        continue
                    name = attr.value.decode(errors="replace")
                    if name in names and addr.value & ~1 == symbols[name][0]:
                        definitions.setdefault(name, []).append(_parameters(die, names[name], profile.name))
    layouts = {name: rows[0] for name, rows in definitions.items() if len(rows) == 1}
    # Only the fixed one-word wait operands have a catalog ABI when debug types are unavailable.
    if profile.name not in _CONFIGURABLE:
        for name, index in names.items():
            if index is not None and name not in definitions:
                layouts[name] = {index: (index, 4)}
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
