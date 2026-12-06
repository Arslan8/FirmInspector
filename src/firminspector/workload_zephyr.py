"""Zephyr linked kernel objects and direct service ABIs on Cortex-M."""
from elftools.common.exceptions import DWARFError, ELFError

from .workload_apis import Creator, Operation


def _aliases(rows):
    # Zephyr's generated system call may directly invoke the z_impl entry.
    return {p + name: spec for name, spec in rows.items() for p in ("", "z_impl_")}


_CREATORS = {
    "sem": ("semaphore", {"initial_count": 1, "limit": 2}),
    "mutex": ("mutex", {}),
    "msgq": ("message_queue", {"message_bytes": 2, "max_messages": 3}),
    "queue": ("queue", {}),
    "event": ("event", {}),
    "pipe": ("pipe", {"buffer_bytes": 2}),
    "timer": ("timer", {"expiry_callback": 1, "stop_callback": 2}),
}
CREATORS = _aliases({"k_" + name + "_init": Creator(kind, kind, 0, fields)
                     for name, (kind, fields) in _CREATORS.items()})

_ACTIONS = {
    "sem": {"take": "take", "give": "give", "reset": "reset", "count_get": "get_count"},
    "mutex": {"lock": "acquire", "unlock": "release"},
    "msgq": {"get": "receive", "put": "send", "peek": "peek", "purge": "purge",
             "num_free_get": "spaces_available", "num_used_get": "messages_waiting"},
    "queue": {"get": "receive", "append": "send", "prepend": "send_front", "is_empty": "is_empty"},
    "event": {"post": "post_bits", "set": "set_bits", "wait": "wait_bits", "wait_all": "wait_all_bits"},
    "pipe": {"put": "write", "get": "read", "write": "write", "read": "read"},
    "timer": {"start": "start", "stop": "stop", "status_get": "get_status", "status_sync": "wait_expiry"},
}
OPERATIONS = _aliases({"k_" + family + "_" + suffix: Operation(_CREATORS[family][0], action, from_isr=None)
                       for family, actions in _ACTIONS.items() for suffix, action in actions.items()})
STRUCTS = {"k_" + family: kind for family, (kind, _) in _CREATORS.items()}


def describe_creation(api, words):
    spec = CREATORS[api]
    return spec.kind, {key: words[i] for key, i in spec.parameter_args.items() if words[i] is not None}


def describe_operation(api, words):
    return OPERATIONS[api].operation, {}


def storage_declarations(im):
    """A named, allocated struct is evidence of storage. Initialization is a separate fact."""
    if not im.elf.has_dwarf_info(strict=True):
        return []
    found, conflicts = {}, set()
    try:
        info = im.elf.get_dwarf_info(relocate_dwarf_sections=False, follow_links=False)
        for unit in info.iter_CUs():
            for var in unit.get_top_DIE().iter_children():
                if var.tag != "DW_TAG_variable":
                    continue
                attrs = var.attributes
                name, loc = attrs.get("DW_AT_name"), attrs.get("DW_AT_location")
                if (not name or not isinstance(name.value, bytes) or not loc or loc.form != "DW_FORM_exprloc"
                        or len(loc.value) != 5 or loc.value[0] != 3 or "DW_AT_type" not in attrs):
                    continue
                name = name.value.decode("utf-8", "replace")
                address = int.from_bytes(loc.value[1:], "little")
                symbols = [obj for obj in im.objects.get(name, ()) if obj.source == "symbol" and obj.addr == address]
                if not symbols or not address or not im.contains(address, 1):
                    continue
                typ = var.get_DIE_from_attribute("DW_AT_type")
                for _ in range(12):
                    if typ.tag not in ("DW_TAG_typedef", "DW_TAG_volatile_type", "DW_TAG_const_type"):
                        break
                    if "DW_AT_type" not in typ.attributes:
                        break
                    typ = typ.get_DIE_from_attribute("DW_AT_type")
                tag, size = typ.attributes.get("DW_AT_name"), typ.attributes.get("DW_AT_byte_size")
                if typ.tag != "DW_TAG_structure_type" or not size or not tag:
                    continue
                kind = STRUCTS.get(tag.value.decode("ascii", "replace"))
                if kind is None or {obj.size for obj in symbols} != {size.value}:
                    continue
                row = dict(site=address, storage_address=address, name=name, kind=kind, family=kind,
                           origin="storage_declaration", evidence="dwarf_type_and_object_symbol",
                           handle_source="argument", storage_arg=None, caller_pc=None, attributes={})
                if address in found and row != found[address]:
                    conflicts.add(address)
                found[address] = row
    except (DWARFError, ELFError, AttributeError, KeyError, TypeError, ValueError):
        return []
    return [found[a] for a in sorted(found.keys() - conflicts)]
