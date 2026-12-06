"""Read a FirmBOLT copy-origin section when present in a linked ELF."""
import json

ORIGINS_SECTION = ".firmbolt.rtos.origins"
ORIGINS_SCHEMA = "firmbolt.rtos.origins.v1"


def read_origins(elf):
    """The copy->original table of a specialized image, or None."""
    section = elf.get_section_by_name(ORIGINS_SECTION)
    if section is None:
        return None
    table = json.loads(section.data().decode("utf-8"))
    if table.get("schema") != ORIGINS_SCHEMA:
        raise ValueError("unsupported RTOS origins table")
    return table
