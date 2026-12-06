"""Resolve proven Thumb jump-table successors."""
import struct
from capstone import arm as A


def _decode_table(ins, before, insns, entries, read_data, in_it):
    pc = ins.address
    lookup = ins.operands[0]
    width = 2 if ins.id == A.ARM_INS_TBH else 1
    first, second = struct.unpack("<HH", ins.bytes)
    # TBB/TBH read the table at the instruction address + 4 at either halfword
    # alignment (PC is not word-aligned for them, unlike a literal load).
    if (lookup.type != A.ARM_OP_MEM or lookup.mem.base != A.ARM_REG_PC
            or not A.ARM_REG_R0 <= lookup.mem.index <= A.ARM_REG_R12
            or first != 0xe8df or second != (0xf000 | ((width-1) << 4) | (lookup.mem.index-A.ARM_REG_R0))):
        raise ValueError("caller_switch_not_pc_relative")
    guard = before.get(pc)
    cmp = before.get(guard.address) if guard else None
    if (not guard or guard.id != A.ARM_INS_B or guard.cc != A.ARM_CC_HI or not cmp
            or cmp.id != A.ARM_INS_CMP or len(cmp.operands) != 2 or cmp.operands[0].type != A.ARM_OP_REG
            or cmp.operands[0].reg != lookup.mem.index or cmp.operands[1].type != A.ARM_OP_IMM
            or {cmp.address, guard.address, pc}.intersection(in_it)):
        raise ValueError("caller_switch_missing_unsigned_bound")
    protected = {guard.address, pc}
    if protected.intersection(entries):
        raise ValueError("caller_switch_bound_has_alternate_entry")
    base = pc + 4
    raw = read_data(base, width * (cmp.operands[1].imm + 1))
    if not raw:
        raise ValueError("caller_switch_missing_readonly_entries")
    targets = tuple(base + 2*int.from_bytes(raw[i:i+width], "little") for i in range(0, len(raw), width))
    if any(target not in insns or target in in_it for target in targets):
        raise ValueError("caller_switch_case_not_a_decoded_boundary")
    return lookup.mem.index, targets, protected


def decode_tables(insns, entries, read_data, in_it):
    """Recover all bounded successors; a rejected table keeps its precise reason."""
    before = {ins.address + ins.size: ins for ins in insns.values()}
    decoded, refused = {}, {}
    for pc, ins in insns.items():
        if ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH):
            try:
                decoded[pc] = _decode_table(ins, before, insns, entries, read_data, in_it)
            except ValueError as exc:
                refused[pc] = str(exc)
    targets = {target for _, destinations, _ in decoded.values() for target in destinations}
    for pc, (_, _, protected) in decoded.items():
        if protected.intersection(targets):
            refused[pc] = "caller_switch_bound_has_alternate_entry"
    return {pc: (reg, dests) for pc, (reg, dests, _) in decoded.items() if pc not in refused}, refused
