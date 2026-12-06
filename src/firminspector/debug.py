"""Read optional DWARF evidence from the input ELF, without external debug lookups."""
from pathlib import PurePosixPath
from elftools.common.exceptions import DWARFError, ELFError


def _name(die):
    a = die.attributes.get("DW_AT_name")
    if a and isinstance(a.value, bytes):
        return a.value.decode("utf-8","replace")
    return ""


def _array_count(field):
    target=field.get_DIE_from_attribute("DW_AT_type")
    while target and target.tag in {"DW_TAG_typedef","DW_TAG_const_type","DW_TAG_volatile_type"}:
        target=target.get_DIE_from_attribute("DW_AT_type")
    if not target or target.tag != "DW_TAG_array_type":
        return None
    dims=[c for c in target.iter_children() if c.tag=="DW_TAG_subrange_type"]
    if len(dims)!=1:
        return None
    attrs=dims[0].attributes
    if "DW_AT_count" in attrs and isinstance(attrs["DW_AT_count"].value,int):
        return attrs["DW_AT_count"].value
    if "DW_AT_upper_bound" in attrs and isinstance(attrs["DW_AT_upper_bound"].value,int):
        return 1 + attrs["DW_AT_upper_bound"].value - (attrs["DW_AT_lower_bound"].value if "DW_AT_lower_bound" in attrs else 0)
    return None


def inspect_debug(im, enabled):
    facts, sizes = {}, set()
    used = 0
    present=im.elf.has_dwarf_info(strict=True)
    status={"present":present, "enabled":enabled, "relevant_units":0}
    if not enabled or not present:
        return facts,status
    try:
        info=im.elf.get_dwarf_info(relocate_dwarf_sections=False, follow_links=False)
        for cu in info.iter_CUs():
            source=PurePosixPath(_name(cu.get_top_DIE()).replace("\\","/")).name
            # Look only in known kernel translation units. Names alone are never family votes.
            if source not in {"tasks.c","queue.c","list.c","timers.c","thread.c","sem.c","chthreads.c","chschd.c","tx_thread_create.c"}:
                continue
            used+=1
            for die in cu.iter_DIEs():
                if die.tag=="DW_TAG_subprogram" and "DW_AT_low_pc" in die.attributes:
                    name,addr=_name(die),die.attributes["DW_AT_low_pc"].value
                    if name and isinstance(addr,int):
                        addr=addr & ~1 if im.machine=="EM_ARM" else addr
                        if im.contains(addr,4):
                            im.fn.setdefault(addr,name)
                            im.names[name].add("dwarf_code_definition")
                elif source=="tasks.c" and die.tag=="DW_TAG_structure_type" and _name(die) in {"tskTaskControlBlock","tskTCB"}:
                    for field in die.iter_children():
                        if _name(field)=="pcTaskName" and "DW_AT_type" in field.attributes:
                            n=_array_count(field)
                            if n and 0<n<4096:
                                sizes.add(n)
        if len(sizes)==1:
            facts["task_name_bytes"]=next(iter(sizes))
    except (DWARFError,ELFError,KeyError,IndexError,ValueError) as error:
        status["read_error"]=str(error)
    status["relevant_units"]=used
    return facts,status
