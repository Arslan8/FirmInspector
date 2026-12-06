"""Machine attributes required by the Thumb service specializers."""


def thumb2_m_profile(image):
    attributes = image.elf.get_section_by_name(".ARM.attributes")
    arch = {}
    if attributes and hasattr(attributes, "iter_subsections"):
        for subsection in attributes.iter_subsections():
            for group in subsection.iter_subsubsections():
                for attr in group.iter_attributes():
                    arch.setdefault(attr.tag, set()).add(attr.value)
    return (arch.get("TAG_CPU_ARCH_PROFILE") == {ord("M")} and arch.get("TAG_CPU_ARCH") in ({10}, {13})
            and arch.get("TAG_THUMB_ISA_USE") == {2})
