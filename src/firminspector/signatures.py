"""Identify compiled SDK functions by relocation-masked code hashes.

References are unlinked compiler outputs. A short anchor only locates candidates.
The full stable body must match. Ambiguous names, placements and target symbol
disagreements are discarded. These identities are hints for static inspection.
"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path


def masked(data, holes):
    buf = bytearray(data)
    for i in holes:
        buf[i:i+4] = bytes(4)
    return buf


def recover(im, pack_files, *, bundled=()):
    if im.machine != "EM_ARM" or im.order != "little":
        return []
    groups = defaultdict(list)
    for pack_file in pack_files:
        pack = json.loads(Path(pack_file).read_text())
        if pack.get("format") != "firminspector-thumb-rel-v1":
            raise ValueError(f"unsupported signature format in {pack_file}")
        for pat in pack["functions"]:
            anchor = bytes.fromhex(pat["anchor"])
            size = pat["size"]
            off = pat["offset"]
            if not 12 <= len(anchor) <= size <= 65536 or not 0 <= off <= size-len(anchor) or any(
                    not 0 <= i <= size-4 for i in pat["holes"]):
                raise ValueError("invalid function signature extent")
            family = pack["source"].split("@", 1)[0] if pack_file in bundled else None
            groups[anchor].append((pat, pack["source"], family))
    names = defaultdict(set)
    sites = defaultdict(set)
    origin = defaultdict(set)
    families = defaultdict(set)
    for anchor, patterns in groups.items():
        for base, data in im.exec_sections:
            pos = data.find(anchor)
            while pos >= 0:
                for p, source, family in patterns:
                    start = pos - p["offset"]
                    end = start + p["size"]
                    if start < 0 or end > len(data) or (base + start) % 2:
                        continue
                    if sha256(masked(data[start:end], p["holes"])).hexdigest() == p["sha256"]:
                        name, pc = p["name"], base+start
                        names[pc].add(name)
                        sites[name].add(pc)
                        origin[pc, name].add(source)
                        if family:
                            families[pc, name].add(family)
                pos = data.find(anchor, pos+1)
    accepted = []
    for pc, opts in sorted(names.items()):
        if len(opts) != 1:
            continue
        name, = opts
        if len(sites[name]) != 1 or (pc in im.fn and im.fn[pc] != name):
            continue
        im.names[name].add("sdk_code_signature")
        im.fn.setdefault(pc, name)
        accepted.append({"name":name, "address":pc, "sources":sorted(origin[pc,name]),
                         "bundled_reference_families":sorted(families[pc,name])})
    return accepted
