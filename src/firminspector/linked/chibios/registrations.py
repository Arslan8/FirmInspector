"""Recover task candidates from ChibiOS registration sites and checked relocations."""
from collections import defaultdict

from capstone import arm as A
from elftools.elf.relocation import RelocationSection

from ..catalog import entry_operand


def _function_literals(image):
    literals = {}
    for section in image.elf.iter_sections():
        if not isinstance(section, RelocationSection):
            continue
        owner = image.elf.get_section(section["sh_info"])
        if not owner["sh_flags"] & 2 or owner["sh_flags"] & 1:
            continue
        symbols = image.elf.get_section(section["sh_link"])
        for reloc in section.iter_relocations():
            if reloc["r_info_type"] != 2:  # R_ARM_ABS32
                continue
            symbol = symbols.get_symbol(reloc["r_info_sym"])
            if symbol["st_info"]["type"] != "STT_FUNC":
                continue
            address, value = reloc["r_offset"], symbol["st_value"]
            if (not value & 1 or address % 4 or address < owner["sh_addr"]
                    or address + 4 > owner["sh_addr"] + owner["sh_size"]):
                continue
            if image.read(address, 4) == value.to_bytes(4, "little"):
                literals[address] = value & ~1
    return literals


def _registration_target(body, pc, operand, literals):
    # A local argument setup is evidence of a possible registration along this
    # path. It is used only for ranking. Never publish a constant call argument
    # from this observation because an indirect entry may bypass the setup.
    ends = {ins.address + ins.size: ins for ins in body.values()}
    register = A.ARM_REG_R3 if operand == 3 else None
    while pc in ends:
        ins = ends[pc]
        pc = ins.address
        if (ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) or ins.id == A.ARM_INS_IT
                or ins.id in (A.ARM_INS_BL, A.ARM_INS_BLX, A.ARM_INS_CBZ, A.ARM_INS_CBNZ)
                or A.ARM_REG_PC in ins.regs_access()[1]):
            return None
        args = ins.operands
        if register is None:
            if (ins.id == A.ARM_INS_STR and len(args) == 2 and args[1].type == A.ARM_OP_MEM
                    and args[1].mem.base == A.ARM_REG_SP and not args[1].mem.index
                    and args[1].mem.disp == (operand - 4) * 4 and not ins.writeback):
                register = args[0].reg
            elif ins.mnemonic.startswith(("str", "stm", "push")) or A.ARM_REG_SP in ins.regs_access()[1]:
                return None
        elif register in ins.regs_access()[1]:
            if (ins.id == A.ARM_INS_LDR and len(args) == 2 and args[0].reg == register
                    and args[1].type == A.ARM_OP_MEM and args[1].mem.base == A.ARM_REG_PC
                    and not args[1].mem.index and not ins.writeback):
                return literals.get(((pc + 4) & ~3) + args[1].mem.disp)
            return None
    return None


def registered_tasks(image, program, *, immutable_literals=False):
    literals = _function_literals(image) if immutable_literals else {}
    tasks = defaultdict(list)
    unresolved = []
    for routine, entries in program.names.items():
        operand = entry_operand("chibios", routine)
        if operand is None:
            continue
        if len(entries) != 1:
            continue
        for owner, pc in program.callers[next(iter(entries))]:
            entry = _registration_target(program.decode(program.funcs[owner]), pc,
                                         operand, literals)
            if entry in program.funcs:
                tasks[entry].append(pc)
            else:
                unresolved.append(pc)
    return tasks, unresolved
