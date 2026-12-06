"""Identify compiled SDK functions by relocation-masked code hashes.

References are unlinked compiler outputs. A short anchor locates candidates.
The verifier checks the whole body on invariant bits. Layout references also
check the direct-call relationships. Ambiguous identities are discarded.
"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

from .layout_signatures import matches_layout, stable_bytes, validate_layout


def masked(data, holes):
    return stable_bytes(data, holes, ())


def recover(im, pack_files, *, bundled=()):
    if im.machine != "EM_ARM" or im.order != "little":
        return []
    groups = defaultdict(list)
    for pack_file in pack_files:
        pack = json.loads(Path(pack_file).read_text())
        layout = pack.get("format") == "firminspector-thumb-layout-v1"
        if not layout and pack.get("format") != "firminspector-thumb-rel-v1":
            raise ValueError(f"unsupported signature format in {pack_file}")
        for pat in pack["functions"]:
            anchor = bytes.fromhex(pat["anchor"])
            size = pat["size"]
            off = pat["offset"]
            if not 12 <= len(anchor) <= size <= 65536 or not 0 <= off <= size-len(anchor) or any(
                    not 0 <= i <= size-4 for i in pat["holes"]):
                raise ValueError("invalid function signature extent")
            family = pack["source"].split("@", 1)[0] if pack_file in bundled else None
            if layout:
                validate_layout(pat)
            groups[anchor].append((pat, pack["source"], family, layout))
    names = defaultdict(set)
    sites = defaultdict(set)
    origin = defaultdict(set)
    families = defaultdict(set)
    methods = defaultdict(set)
    for anchor, patterns in groups.items():
        for base, data in im.exec_sections:
            pos = data.find(anchor)
            while pos >= 0:
                for p, source, family, layout in patterns:
                    start = pos - p["offset"]
                    end = start + p["size"]
                    if start < 0 or end > len(data) or (base + start) % 2:
                        continue
                    raw = data[start:end]
                    if layout:
                        valid = matches_layout(p, raw, base + start, im.exec_sections)
                    else:
                        valid = sha256(masked(raw, p["holes"])).hexdigest() == p["sha256"]
                    if valid:
                        name, pc = p["name"], base+start
                        names[pc].add(name)
                        sites[name].add(pc)
                        origin[pc, name].add(source)
                        methods[pc, name].add("sdk_layout_signature" if layout else "sdk_code_signature")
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
        im.names[name].update(methods[pc, name])
        im.fn.setdefault(pc, name)
        accepted.append({"name":name, "address":pc, "sources":sorted(origin[pc,name]),
                         "match_methods": sorted(methods[pc, name]),
                         "bundled_reference_families":sorted(families[pc,name])})
    return accepted
