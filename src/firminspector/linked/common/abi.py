"""Recover register usage from ARM ELF attributes."""


def _r9_is_callee_saved(image):
    """Arm addenda32: omitted Tag_ABI_PCS_R9_use in AEABI means R9 is V6."""
    if image is None:
        return False
    sec = image.elf.get_section_by_name(".ARM.attributes")
    if not sec or not hasattr(sec, "iter_subsections"):
        return False
    scopes = [scope for sub in sec.iter_subsections("aeabi") for scope in sub.iter_subsubsections()]
    return (any(scope.header.tag == "TAG_FILE" for scope in scopes)
            and all(attr.value == 0 for scope in scopes
                    for attr in scope.iter_attributes("TAG_ABI_PCS_R9_USE")))
