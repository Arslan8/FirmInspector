"""Decode the supported 32-bit integer FreeRTOS layout from captured SRAM."""

from struct import iter_unpack, unpack_from


class Memory:
    def __init__(self, ranges):
        self.ranges = ranges

    def read(self, address, size):
        for start, data in self.ranges:
            off = address - start
            if 0 <= off and off + size <= len(data):
                return data[off : off + size]
        return None

    def word(self, address):
        data = self.read(address, 4)
        return None if data is None else int.from_bytes(data, "little")


def _executable(address, code):
    return any(start <= address and address + 2 <= end for start, end in code)


def frame_at(memory, sw_sp, code):
    """The non-FP port saves R4-R11, then restores the basic exception frame."""
    if sw_sp is None or sw_sp & 3:
        return None
    block = memory.read(sw_sp + 32, 32)
    if block is None:
        return None
    words = unpack_from("<8I", block)
    lr, pc, xpsr = words[5:]
    if pc & 1 or not _executable(pc, code) or not xpsr & (1 << 24) or xpsr & 0x1FF:
        return None
    return dict(
        frame=sw_sp + 32,
        pc=pc,
        lr=lr,
        xpsr=xpsr,
        thread_sp=sw_sp + 64 + (4 if xpsr & 0x200 else 0),
    )


def _list_head(memory, address):
    data = memory.read(address, 20)
    if data is None:
        return None
    length, _, end_key, right, left = unpack_from("<5I", data)
    if (
        length > 65535
        or end_key not in (0xFFFF, 0xFFFFFFFF)
        or memory.word(right + 8) != address + 8
        or memory.word(left + 4) != address + 8
    ):
        return None
    return length, end_key


def linked_task(memory, owner):
    """Verify TCB-owned list items, stack bounds and linked list membership.

    For the supported no-MPU FreeRTOS port, 16/32-bit ticks use identical
    pointer offsets. For the 16-bit format, a zero upper padding halfword is
    required when interpreting the list sentinel. Other layouts stay unknown.
    """
    block = memory.read(owner, 52)
    if block is None or owner & 3:
        return None
    (
        top,
        _,
        nxt,
        prev,
        state_owner,
        container,
        event_key,
        _,
        _,
        event_owner,
        _,
        priority,
        bottom,
    ) = unpack_from("<13I", block)
    node = owner + 4
    head = _list_head(memory, container)
    if (
        state_owner != owner
        or event_owner != owner
        or priority > 63
        or not bottom <= top
        or memory.word(bottom) is None
        or memory.word(nxt + 8) != node
        or memory.word(prev + 4) != node
        or not head
        or not head[0]
    ):
        return None
    # An element must belong to the referenced circular list; a pair of
    # self-consistent but disconnected neighbours does not prove membership.
    current = memory.word(container + 12)
    for _ in range(head[0]):
        if current == node:
            break
        if current is None or current == container + 8:
            return None
        current = memory.word(current + 4)
    else:
        return None
    namebuf = memory.read(owner + 52, 32) or b""
    name, nul, _ = namebuf.partition(b"\x00")
    name = (
        name.decode("ascii")
        if nul and name and all(32 <= c < 127 for c in name)
        else None
    )
    return dict(
        tcb=owner,
        state_list=container,
        event_key=event_key,
        priority=priority,
        name=name,
    )


def startup_tasks(memory, code, selected):
    """Find RAM references to new exception frames, then verify their owners."""
    found = []
    for start, data in memory.ranges:
        for i, (candidate,) in enumerate(iter_unpack("<I", data[: len(data) // 4 * 4])):
            if candidate & 3 or memory.word(candidate + 60) != (1 << 24):
                continue
            frame = frame_at(memory, candidate, code)
            if (
                not frame
                or not frame["lr"] & 1
                or not _executable(frame["lr"] & ~1, code)
            ):
                continue
            task = linked_task(memory, start + i * 4)
            if task:
                found.append(
                    dict(
                        task,
                        initial_frame=frame["frame"],
                        entry=frame["pc"],
                        return_address=frame["lr"],
                    )
                )
    # The first task selected by SVC supplies the independently observed
    # current TCB. Its priority indexes the real ready-list array. Every lower
    # priority must have a valid circular list, even an empty one.
    first = next((t for t in found if t["tcb"] == selected), None)
    if first is None:
        return []
    base = first["state_list"] - first["priority"] * 20
    if any(
        _list_head(memory, base + 20 * i) is None for i in range(first["priority"] + 1)
    ):
        return []
    accepted = []
    for t in found:
        if t["return_address"] != first["return_address"]:
            continue
        if t["state_list"] == base + t["priority"] * 20:
            t["startup_state"] = "ready"
        elif t["event_key"] + t["priority"] == first["event_key"] + first["priority"]:
            # A suspended or delayed task still has a TCB, initialized frame
            # and state item, but its state list cannot establish its priority.
            t["startup_state"] = "other_linked"
        else:
            continue
        accepted.append(t)
    return accepted
