"""Locate paired Cortex-M port handlers from read-only firmware bytes.

The matched GCC/FreeRTOS port saves R4-R11 using PSP, stores the result at
offset zero in the current thread's control block, invokes the scheduler, and
reloads through the same global slot. The startup SVC restores through that
same slot. No function addresses, ELF symbol names or DWARF enter this test.
"""

from itertools import chain
from struct import unpack_from

from capstone import CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB, Cs
from capstone.arm import ARM_OP_MEM, ARM_REG_PC


def _read(regions, addr, size):
    for base, data in regions:
        offset = addr - base
        if 0 <= offset and offset + size <= len(data):
            return data[offset : offset + size]
    return None


def _handler(regions, pc, startup):
    code = next(
        (
            data[pc - base : pc - base + 160]
            for base, data in regions
            if base <= pc < base + len(data)
        ),
        b"",
    )
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    decoder.detail = True
    ops = []
    literal = None
    for ins in decoder.disasm(code, pc):
        op = ins.mnemonic.removesuffix(".w") + " " + ins.op_str.replace(" ", "")
        if (
            ins.mnemonic in ("ldr", "ldr.w")
            and ins.op_str.startswith("r3, [pc,")
            and len(ins.operands) == 2
            and ins.operands[1].type == ARM_OP_MEM
            and ins.operands[1].mem.base == ARM_REG_PC
        ):
            if literal is not None:
                return None
            addr = ((ins.address + 4) & ~3) + ins.operands[1].mem.disp
            literal = addr
            op = "load-global"
        ops.append(op)
        if op == "bx lr":
            break
        if ins.mnemonic.startswith("b") and ins.mnemonic != "bl":
            return None
    if not literal or not ops or ops[-1] != "bx lr":
        return None
    saved = "r4,r5,r6,r7,r8,sb,sl,fp"
    for fp in (False, True):
        integer_set = "{" + saved + (",lr" if fp else "") + "}"
        restore = ["ldr r1,[r3]", "ldr r0,[r1]", "ldm r0!," + integer_set]
        conditional_fp = ["tst lr,#0x10", "it eq"]
        fregs = "{" + ",".join(f"s{i}" for i in range(16, 32)) + "}"
        suffix = (
            [*conditional_fp, "vldmiaeq r0!," + fregs] if fp and not startup else []
        )
        expected_restore = [*restore, *suffix, "msr psp,r0", "isb sy"]
        if startup:
            expected = [
                "load-global",
                *expected_restore,
                "mov r0,#0",
                "msr basepri,r0",
                *([] if fp else ["orr lr,lr,#0xd"]),
                "bx lr",
            ]
            if ops != expected:
                continue
        else:
            prefix = ["mrs r0,psp", "isb sy", "load-global", "ldr r2,[r3]"]
            prefix += [*conditional_fp, "vstmdbeq r0!," + fregs] if fp else []
            prefix += ["stmdb r0!," + integer_set, "str r0,[r2]"]
            end = [*expected_restore, "bx lr"]
            if ops[: len(prefix)] != prefix or ops[-len(end) :] != end:
                continue
            # The port preserves the global-slot register across its scheduler
            # call. Restrict the intervening code to documented interrupt masking.
            middle = ops[len(prefix) : -len(end)]
            preserved = {
                ("push {r3,lr}", "pop {r3,lr}"),
                ("push {r0,r3}", "pop {r0,r3}"),
                ("str r3,[sp,#-0x4]!", "pop {r3}"),
                ("str r3,[sp,#-4]!", "pop {r3}"),
            }
            if len(middle) < 7 or (middle[0], middle[-1]) not in preserved:
                continue
            body = [op for op in middle[1:-1] if op not in ("isb sy", "dsb sy")]
            if (
                len(body) != 5
                or not body[0].startswith("mov r0,#")
                or body[1] != "msr basepri,r0"
                or not body[2].startswith("bl #")
                or body[3:] != ["mov r0,#0", "msr basepri,r0"]
            ):
                continue
        return literal, ins.address, ("cortex-m-fp" if fp else "cortex-m3-integer")
    return None


def find_restore_pair(loaded, executable):
    """Return the unique matching pair, or None when absent or ambiguous."""
    pairs = {}
    for base, data in loaded:
        # Keep the start as well: some load containers place the table in an
        # unaligned image segment. Subsequent VTOR tables are naturally aligned.
        offsets = chain((0,), range((-base) % 128 or 128, len(data) - 63, 128))
        for pos in offsets:
            if pos + 64 > len(data):
                continue
            sp, reset = unpack_from("<II", data, pos)
            (svc,) = unpack_from("<I", data, pos + 44)
            (pend,) = unpack_from("<I", data, pos + 56)
            # Some linkers encode the last byte of SRAM as initial MSP.
            if (
                not 0x10000000 < sp <= 0x40000000
                or sp % 4 not in (0, 3)
                or svc == pend
                or not reset & svc & pend & 1
                or _read(executable, reset - 1, 2) is None
            ):
                continue
            s = _handler(executable, svc - 1, True)
            p = _handler(executable, pend - 1, False)
            if not s or not p or s[2] != p[2]:
                continue
            literal = _read(loaded, s[0], 4)
            if literal is None or _read(loaded, p[0], 4) != literal:
                continue
            slot = int.from_bytes(literal, "little")
            if slot % 4 or not 0x10000000 <= slot < 0x40000000:
                continue
            key = (slot, s[1], p[1])
            pairs.setdefault(
                key,
                dict(
                    vector_base=base + pos,
                    current_tcb_slot=slot,
                    svc_entry=svc - 1,
                    pendsv_entry=pend - 1,
                    svc_return=s[1],
                    pendsv_return=p[1],
                    profile=s[2],
                ),
            )
    return next(iter(pairs.values())) if len(pairs) == 1 else None
