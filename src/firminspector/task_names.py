"""Recover a missing name when its argument comes from a verified private pointer."""
from collections import defaultdict

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A

from .global_values import private_pointer_values
from .thumb_sites import decode_function, workload_states


def private_task_names(elf, image, calls, name_args):
    needed = defaultdict(list)
    for site, owner, target, words, _, _ in calls:
        index = name_args.get(target)
        if index is not None and words[index] is None and owner in image.sizes:
            needed[owner].append((site, index))
    if not needed or not elf.has_dwarf_info(strict=True):
        return {}

    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    callers = {}
    candidates = set()
    for owner in needed:
        body, _, unresolved = decode_function(image, decoder, owner)
        if unresolved or not body:
            continue
        reads = set()

        def note_read(pc, addr):
            if addr in image.isolated_data_words:
                reads.add(addr)
            return image.word(addr)

        workload_states(image, owner, body, note_read)
        if reads:
            callers[owner] = body, reads
            candidates.update(reads)
    if not candidates:
        return {}
    proven = private_pointer_values(elf, image, candidates=candidates)
    names = {}
    for owner, (body, reads) in callers.items():
        for slot in sorted(reads.intersection(proven)):
            value, evidence = proven[slot]
            name = image.string(value)
            if name is None:
                continue
            # Enable one verified source per pass so the receipt identifies the
            # object that actually supplied this argument through all CFG paths.
            load_sites = set(evidence["reads"])

            def read_word(pc, addr):
                return value if pc in load_sites and addr == slot else image.word(addr)

            states = workload_states(image, owner, body, read_word)
            for site, index in needed[owner]:
                regs, stack = states.get(site, ({}, {}))
                passed = regs.get(A.ARM_REG_R0 + index) if index < 4 else stack.get(4 * (index - 4))
                if passed == value:
                    names[site] = name, evidence
    return names
