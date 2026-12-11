"""Recognize a direct scheduler call blocked by a non-returning call in main."""
from functools import lru_cache

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, arm as A

from .linked.freertos.caller_facts import it_members
from .linked.freertos.discovery.cfg import instruction_edges, direct_target
from .thumb_sites import decode_function


def blocked_scheduler_call(image, scheduler):
    mains = [pc for pc, name in image.functions.items() if name == "main"]
    if len(mains) != 1 or scheduler not in image.functions.values():
        return None
    main = mains[0]
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True

    @lru_cache(None)
    def instructions(entry):
        # Withhold the diagnosis outside small, fully decoded, unpredicated
        # functions. Crossing a symbol boundary or unresolved exit is inconclusive.
        if not 0 < image.sizes.get(entry, 0) <= 2048:
            return {}
        body, _, incomplete = decode_function(image, decoder, entry)
        return {} if incomplete or it_members(body) else body

    @lru_cache(None)
    def stop(entry, depth):
        body = instructions(entry)
        if not depth or not body:
            return None
        pending, visited, sinks = [entry], set(), set()
        while pending:
            pc = pending.pop()
            if pc in visited:
                continue
            visited.add(pc)
            ins = body.get(pc)
            if ins is None:
                return None
            dst = direct_target(ins)
            successors = instruction_edges(ins, (), {})
            if ins.id == A.ARM_INS_BL:
                blocked = stop(dst, depth - 1)
                if blocked:
                    path, loop = blocked
                    sinks.add((((entry, pc, dst), *path), loop))
                    continue
            elif ins.id == A.ARM_INS_BLX:
                return None
            if successors == (pc,):
                sinks.add(((), pc))
            if None in successors:
                return None
            pending.extend(successors)
        # A normal return, unknown transfer, or two distinct stop sites cannot
        # support the single explanatory chain emitted by this diagnosis.
        return next(iter(sinks)) if len(sinks) == 1 else None

    body = instructions(main)
    starts = [pc for pc, ins in body.items() if ins.id == A.ARM_INS_BL
              and image.functions.get(direct_target(ins)) == scheduler]
    if len(starts) != 1:
        return None
    site = starts[0]
    # Only certify a straight-line prefix from the ordinary entry to this site.
    # A conditional bypass of the alleged blocking call invalidates the proof.
    pc, calls = main, []
    while pc != site:
        ins = body.get(pc)
        if ins is None or pc > site or ins.id == A.ARM_INS_BLX or instruction_edges(ins, (), {}) != (pc + ins.size,):
            return None
        if ins.id == A.ARM_INS_BL:
            calls.append((main, pc, direct_target(ins)))
        pc += ins.size
    for call in calls:
        blocked = stop(call[2], 3)
        if blocked:
            path, loop = blocked
            return dict(status="blocked_main_call", scheduler=scheduler, site=site, loop_pc=loop,
                        blocking_calls=[dict(caller=image.functions[owner], site=ins,
                                             callee=image.functions[dst]) for owner, ins, dst in (call, *path)])
    return None
