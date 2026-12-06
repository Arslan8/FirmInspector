"""Independent Nordic release object census from original symbols and DWARF.

Records use linker start/end symbols, individual STT_OBJECT extents, and field
offsets/widths in the original DWARF types. No FirmInspector imports.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
from elftools.elf.elffile import ELFFile

TYPES = {
    "_static_thread_data": {"init_prio": "priority", "init_entry": "entry"},
    "k_sem": {"count": "initial_count", "limit": "limit"},
}


def field_structs(elf):
    layouts = {}
    for cu in elf.get_dwarf_info().iter_CUs():
        for die in cu.iter_DIEs():
            if (
                die.tag != "DW_TAG_structure_type"
                or "DW_AT_byte_size" not in die.attributes
            ):
                continue
            key = die.attributes.get("DW_AT_name")
            name = key.value.decode() if key else None
            if name not in TYPES or name in layouts:
                continue
            fields = {}
            for mem in die.iter_children():
                key = mem.attributes.get("DW_AT_name")
                field = key.value.decode() if key else None
                if field not in TYPES[name]:
                    continue
                dtype = mem.get_DIE_from_attribute("DW_AT_type")
                while dtype.tag in (
                    "DW_TAG_typedef",
                    "DW_TAG_volatile_type",
                    "DW_TAG_const_type",
                ):
                    dtype = dtype.get_DIE_from_attribute("DW_AT_type")
                size_attr = dtype.attributes.get("DW_AT_byte_size")
                width = (
                    size_attr.value
                    if size_attr
                    else cu["address_size"]
                    if dtype.tag == "DW_TAG_pointer_type"
                    else None
                )
                assert width
                fields[TYPES[name][field]] = (
                    mem.attributes["DW_AT_data_member_location"].value,
                    width,
                )
            assert len(fields) == len(TYPES[name])
            layouts[name] = (die.attributes["DW_AT_byte_size"].value, fields)
            if len(layouts) == 2:
                return layouts
    raise RuntimeError("incomplete original DWARF object type information")


def census(path):
    with path.open("rb") as f:
        elf = ELFFile(f)
        syms = list(elf.get_section_by_name(".symtab").iter_symbols())
        layouts = field_structs(elf)
        table = {s.name: s["st_value"] for s in syms}
        out = {}
        for kind, prefix, structname in (
            ("tasks", "__static_thread_data", "_static_thread_data"),
            ("semaphores", "_k_sem", "k_sem"),
        ):
            start, end = [table[prefix + "_list_" + b] for b in ("start", "end")]
            stride, fields = layouts[structname]
            objects = {}
            for s in syms:
                addr = s["st_value"]
                if (
                    s["st_info"]["type"] != "STT_OBJECT"
                    or not start <= addr < end
                    or s["st_size"] != stride
                ):
                    continue
                sec = elf.get_section(s["st_shndx"])
                rel = addr - sec["sh_addr"]
                data = sec.data()[rel : rel + stride]
                attrs = {}
                for key, (off, width) in fields.items():
                    val = int.from_bytes(
                        data[off : off + width], "little", signed=key == "priority"
                    )
                    attrs[key] = val & ~1 if key == "entry" else val
                if addr in objects:
                    assert all(objects[addr][k] == v for k, v in attrs.items())
                objects[addr] = dict(site=addr, symbol=s.name, size=stride, **attrs)
            assert list(sorted(objects)) == list(range(start, end, stride))
            out[kind] = list(objects.values())
        return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("campaign", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    records = []
    scores = {}
    for row in json.loads((a.campaign / "inventory.json").read_bytes()):
        if row["group"] != "vendor-release" or row["family"] != "Zephyr":
            continue
        truth = census(Path(row["path"]))
        hist = Counter(x["priority"] for x in truth["tasks"])
        bymode = {}
        for m in ("original", "symbols", "stripped", "neutral"):
            report = json.loads(
                (
                    a.campaign / "reports" / (row["sha256"][:16] + "-" + m + ".json")
                ).read_bytes()
            )
            mode = {}
            for group in ("tasks", "semaphores"):
                label = {x["site"]: x for x in truth[group]}
                got = {
                    r["site"]: r
                    for r in report["workload"][group]
                    if r.get("origin") == "static_descriptor"
                }
                assert len(got) == len(
                    [
                        r
                        for r in report["workload"][group]
                        if r.get("origin") == "static_descriptor"
                    ]
                )
                c = Counter(
                    tp=len(got.keys() & label.keys()),
                    fp=len(got.keys() - label.keys()),
                    fn=len(label.keys() - got.keys()),
                )
                for field in (
                    ("priority", "entry")
                    if group == "tasks"
                    else ("initial_count", "limit")
                ):
                    for site, t in label.items():
                        actual = got.get(site, {}).get(field)
                        c[
                            field
                            + (
                                "_correct"
                                if actual == t[field]
                                else "_missing"
                                if actual is None
                                else "_wrong"
                            )
                        ] += 1
                mode[group] = c
                scores.setdefault(m + "/" + group, Counter()).update(c)
            bymode[m] = mode
        records.append(
            dict(
                release=row["id"],
                oracle=truth,
                initial_priority_histogram=dict(hist),
                all_static_threads_same_priority=len(hist) == 1,
                comparisons=bymode,
            )
        )
    a.output.write_text(
        json.dumps(dict(aggregate=scores, images=records), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
