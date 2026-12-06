from struct import pack_into

from firminspector.runtime_observation.frames import Memory, startup_tasks


def test_frame_scan_requires_scheduler_links_and_preserves_shared_entry():
    # Two prepared tasks have separate stacks and TCBs but the same entry.
    # An adjacent callback object stores that same executable pointer.
    ram = bytearray(2048)
    start = 0x20000000
    first, second = start + 0x100, start + 0x180
    ready = start + 0x40
    sentinel = ready + 8

    def words(addr, *values):
        pack_into("<" + "I" * len(values), ram, addr - start, *values)

    words(ready, 2, sentinel, 0xFFFFFFFF, first + 4, second + 4)
    for i, (tcb, nxt, prev, name) in enumerate(
        ((first, second + 4, sentinel, b"A"), (second, sentinel, first + 4, b"B"))
    ):
        sp = start + 0x280 + i * 0x100
        words(tcb, sp, 0, nxt, prev, tcb, ready, 4, 0, 0, tcb, 0, 0, sp - 16)
        ram[tcb + 52 - start : tcb + 54 - start] = name + b"\0"
        words(sp + 32, 0, 0, 0, 0, 0, 0x131, 0x100, 1 << 24)
    words(start + 0x50C, 0x101)
    mem = Memory([(start, ram)])
    code = [(0x100, 0x160)]
    assert [
        (r["name"], r["entry"], r["priority"]) for r in startup_tasks(mem, code, first)
    ] == [("A", 0x100, 0), ("B", 0x100, 0)]
    assert not startup_tasks(mem, code, start + 0x50C)
    words(first + 4 + 8, start + 0x700)  # A broken list makes the anchor unusable.
    assert not startup_tasks(mem, code, first)
