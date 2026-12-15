"""Service calls whose effect includes an application hook that the image may register.

A notification hook runs inside the service call when the application has
set one: ThreadX's ``*_notify`` callbacks, RT-Thread's data-queue
``evt_notify`` and its object, scheduler, memory and interrupt hooks
(``RT_OBJECT_HOOK_CALL``), and Zephyr's timer ``stop_fn``. The hook's code
is no edge of a task's call walk, so a walk through such a call cannot be
complete. These services stay
services (docs/catalog/README.md, "Notification hooks"); instead a call
whose service reaches a hook site through direct calls is marked
incomplete when the image registers that hook.

The image registers a hook unless it provably does not:

- ThreadX, the data queue and Zephyr timers keep the callback in the
  object, set only through the kernel API (the rule assumes the
  application does not write the control block): ``tx_*_notify``, the
  fourth argument of ``rt_data_queue_init``, and the third argument of
  ``k_timer_init``. Such a setter registers a hook when the image calls it
  with a callback that is not proven null, or when it may be called
  indirectly. A Zephyr timer defined with ``K_TIMER_DEFINE`` (the
  ``_k_timer_list`` area) registers its ``stop_fn`` when that word starts
  non-null; without a DWARF layout of ``struct k_timer`` any such timer
  does.
- RT-Thread keeps each object, scheduler, memory and other kernel hook in a
  static word ``rt_<name>_hook``. The hook is registered when its setter
  ``rt_<name>_sethook`` may be called, when a function other than that
  setter may store to the word (an inlined setter under LTO, or a setter
  with another name, such as ``rt_assert_set_hook``), or when the word's
  initial value is not null. The functions that may load or store the
  word are its hook sites.

A function is a hook site of a word when an address it materializes (a
literal, or any MOVW/MOVT pair on one register) plus an immediate offset it
uses (a load or store offset, or an ADD or SUB immediate) gives the word.
This over-approximates GCC's section anchors and Clang's merged globals. A
function stores to the word when a store's base register may hold an
address that, with the store's offset, gives the word (``_stored_words``).
Both may find more than the code has. They find every access that reaches
the word through its own address or a base plus constant offsets; an
address loaded from memory or passed in a register is not followed, and a
store through a pointer that a loop moves or an unknown index offsets is
assumed to stay inside the C object it started from.

Without ``referenced_indirect_targets`` any linked setter may be called
through a computed address. Under that contract, a setter is called only
by a direct transfer or through a word or immediate that names it.
"""
from collections import defaultdict

from capstone import arm as A

from ..freertos.caller_facts import call_arguments, literal_words

_MASK = 0xffffffff
# (setters, the AAPCS word that carries the callback, functions that call it)
_OBJECT_HOOKS = {
    "threadx": (
        (("_tx_semaphore_put_notify", "_txe_semaphore_put_notify"), 1,
         ("_tx_semaphore_put", "_tx_semaphore_ceiling_put")),
        (("_tx_queue_send_notify", "_txe_queue_send_notify"), 1, ("_tx_queue_send", "_tx_queue_front_send")),
        (("_tx_event_flags_set_notify", "_txe_event_flags_set_notify"), 1, ("_tx_event_flags_set",)),
        (("_tx_thread_entry_exit_notify", "_txe_thread_entry_exit_notify"), 1, ("_tx_thread_terminate",)),
    ),
    "rtthread": (
        (("rt_data_queue_init",), 3, ("rt_data_queue_push", "rt_data_queue_pop")),
    ),
    "zephyr": (
        (("k_timer_init",), 2, ("z_impl_k_timer_stop",)),
    ),
}
# Statically defined objects whose callback word registers a hook:
# (kernel, area start, area end, struct, member, setters, hook sites).
_STATIC_OBJECTS = (
    ("zephyr", "_k_timer_list_start", "_k_timer_list_end", "k_timer", "stop_fn", "k_timer_init",
     ("z_impl_k_timer_stop",)),
)
_WORD_HOOK_KERNELS = {"rtthread"}
HOOK_KERNELS = frozenset(_OBJECT_HOOKS) | _WORD_HOOK_KERNELS


def _entry(image, name):
    rows = [row for row in image.symbols.get(name, ()) if row[2] == "STT_FUNC"]
    return rows[0][0] & ~1 if len(rows) == 1 else None


def _symbol_value(image, name):
    rows = list(image.symbols.get(name, ()))
    return rows[0][0] if len(rows) == 1 else None


def _movw_movt_values(body):
    """Every value a MOVW and a MOVT on the same register may combine to (an over-approximation)."""
    low, high = defaultdict(set), defaultdict(set)
    for ins in body.values():
        if not ins.operands or ins.operands[-1].type != A.ARM_OP_IMM:
            continue
        # Capstone reports MOVW as MOV with the "movw" mnemonic.
        if ins.id == A.ARM_INS_MOVT:
            high[ins.operands[0].reg].add(ins.operands[-1].imm & 0xffff)
        elif ins.id == A.ARM_INS_MOVW or ins.mnemonic.startswith("movw"):
            low[ins.operands[0].reg].add(ins.operands[-1].imm & 0xffff)
    return {top << 16 | bottom for reg in high for top in high[reg] for bottom in low.get(reg, ())}


# A value set widened because it had too many values near a word (a loop's
# moving pointer): it absorbs every set it meets, so the analysis terminates.
_WIDE = frozenset((-1,))
_SET_LIMIT = 16
# A Thumb load or store reaches at most 4095 bytes from its base.
_WINDOW = 0x1000
_CALL_KILLED = (A.ARM_REG_R0, A.ARM_REG_R1, A.ARM_REG_R2, A.ARM_REG_R3, A.ARM_REG_R12, A.ARM_REG_LR)


def _bounded(values, near):
    """``values``, or only those near a word when there are too many, or _WIDE when those are still too many."""
    if _WIDE <= values:
        return _WIDE
    if len(values) <= _SET_LIMIT:
        return values
    kept = frozenset(value for value in values if near(value))
    return _WIDE if len(kept) > _SET_LIMIT else kept


def _known(values):
    return [value for value in values if value >= 0]


def _moved(values, step):
    """Each value plus ``step``; a widened set stays widened."""
    return values if _WIDE <= values else frozenset(value + step & _MASK for value in values)


def _stored_words(image, body, maps, starts, words):
    """The words of ``words`` that a store in ``body`` may write with a value not proven null.

    A flow-sensitive analysis of the values each register may hold that
    come from constants: literal loads, MOV, MOVW and MOVT immediates,
    register copies and ADD/SUB immediates. A set larger than
    ``_SET_LIMIT`` keeps only the values within ``_WINDOW`` of a word (a
    loop counter drops out), and is widened (no value followed) when those
    are still too many. A value loaded from memory or passed in a register
    holds no followed address, nor does other arithmetic on an address; at a
    join each path's values are kept. A call keeps R4-R11 and returns to the
    next instruction. Every instruction is also a root with no
    known values, so code the walk does not reach (behind a table branch)
    is still checked. A store whose data registers all hold only zero
    registers nothing.

    A store writes through every followed value of its base (and of a
    register index) plus its offset; LDM/STM and immediate writeback move
    the base by a constant. A store through a value that is not followed
    (a loop's widened pointer, an unknown index, other arithmetic) is
    assumed to stay inside the C object its address came from, so it
    writes no hook word: each hook word is a scalar of its own, which C
    code writes through its own address, or, after GCC or Clang place it,
    through a section anchor or merged-globals base plus a constant offset.
    The start-up copy and clear loops write the initial value that
    ``_initial`` reads.
    """
    from ..freertos.caller_facts import it_members

    low, high = min(words) - _WINDOW, max(words) + _WINDOW
    near = lambda value: low <= value <= high
    union = lambda left, right: _bounded(left | right, near)
    literals = literal_words(image, body, maps, starts)
    in_it = it_members(body)
    states = {pc: {} for pc in body}
    pending = sorted(body, reverse=True)
    found = set()

    def get(state, reg):
        return state.get(reg, frozenset())

    while pending:
        pc = pending.pop()
        ins, state = body[pc], states[pc]
        after = dict(state)
        ops = ins.operands
        reads, writes = ins.regs_access()
        imm = ops[-1].imm & _MASK if ops and ops[-1].type == A.ARM_OP_IMM else None
        dest = ops[0].reg if ops and ops[0].type == A.ARM_OP_REG else None
        shifted = any(op.shift.type for op in ops)
        if ins.id in _HOOK_STORES:
            for address, width, data in _store_targets(ins, state, get):
                if get(state, data) != frozenset((0,)):
                    found.update((value, width) for value in address)
        if ins.id in (A.ARM_INS_BL, A.ARM_INS_BLX):
            for reg in _CALL_KILLED:
                after.pop(reg, None)
        elif pc in literals and dest is not None:
            after[dest] = frozenset((literals[pc],))
        elif ins.id == A.ARM_INS_MOVT and dest is not None and imm is not None:
            old = get(state, dest)
            after[dest] = old if _WIDE <= old else frozenset((value & 0xffff) | imm << 16 for value in old)
        elif ins.id == A.ARM_INS_MOV and dest is not None and len(ops) == 2 and not shifted:
            after[dest] = frozenset((imm,)) if imm is not None else get(state, ops[1].reg)
        elif (ins.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW) and dest is not None
              and imm is not None and len(ops) in (2, 3) and ops[-2].type == A.ARM_OP_REG and not shifted
              and ops[-2].reg not in (A.ARM_REG_PC, A.ARM_REG_SP)):
            old = get(state, ops[-2].reg)
            delta = -imm if ins.id in (A.ARM_INS_SUB, A.ARM_INS_SUBW) else imm
            after[dest] = _moved(old, delta)
        elif ins.mnemonic.startswith(("ldr", "ldm", "pop")):
            for reg in writes:
                after.pop(reg, None)   # a value from memory is not followed
        else:
            for reg in writes:
                after.pop(reg, None)   # other arithmetic: not followed
        if ins.writeback:
            # A pre- or post-indexed transfer moves its base by its immediate,
            # LDM/STM by the registers it transfers; a register index by anything.
            base, step = _writeback_step(ins)
            loaded = ({op.reg for op in ops[1:]} if ins.id in _MULTI_LOAD
                      else {op.reg for op in ops if op.type == A.ARM_OP_REG} if ins.mnemonic.startswith("ldr")
                      else set())
            if base is not None and base not in loaded:
                values = get(state, base)
                if step is None:
                    after.pop(base, None)
                else:
                    after[base] = _moved(values, step)
        if pc in in_it:
            after = {reg: union(get(state, reg), get(after, reg)) for reg in state.keys() | after.keys()}
        after = {reg: _bounded(values, near) for reg, values in after.items() if values}
        conditional = ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) or pc in in_it
        successors = []
        if ins.id in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
            successors.append(ops[-1].imm & _MASK)
            if ins.id != A.ARM_INS_B or conditional:
                successors.append(pc + ins.size)
        elif ins.id in (A.ARM_INS_BL, A.ARM_INS_BLX) or not (
                (ins.id == A.ARM_INS_BX and ops[0].reg == A.ARM_REG_LR or A.ARM_REG_PC in writes
                 or ins.id in (A.ARM_INS_TBB, A.ARM_INS_TBH)) and not conditional):
            # A call returns to the next instruction (Capstone lists PC among a BL's writes).
            successors.append(pc + ins.size)
        for succ in successors:
            if succ not in states:
                continue
            old = states[succ]
            merged = {reg: union(get(old, reg), get(after, reg)) for reg in old.keys() | after.keys()}
            if merged != old:
                states[succ] = merged
                pending.append(succ)
    return {word for word in words if any(address < word + 4 and word < address + width for address, width in found)}


_HOOK_STORES = {A.ARM_INS_STR, A.ARM_INS_STRB, A.ARM_INS_STRH, A.ARM_INS_STRD, A.ARM_INS_STM, A.ARM_INS_STMDB}
_MULTI_LOAD = {A.ARM_INS_LDM, A.ARM_INS_LDMDB}


def _store_targets(ins, state, get):
    """(possible addresses, width, data register) of each store ``ins`` makes, from the known base values.

    A base or index value that is not followed stays inside its C object
    (see ``_stored_words``).
    """
    ops = ins.operands
    if ins.id in (A.ARM_INS_STM, A.ARM_INS_STMDB):
        bases, data = _known(get(state, ops[0].reg)), [op.reg for op in ops[1:]]
        first = 0 if ins.id == A.ARM_INS_STM else -4 * len(data)
        return [(frozenset(b + first + 4 * i & _MASK for b in bases), 4, reg) for i, reg in enumerate(data)]
    mem = next(op for op in ops if op.type == A.ARM_OP_MEM)
    data = [op.reg for op in ops if op.type == A.ARM_OP_REG]
    bases = _known(get(state, mem.mem.base))
    post = ins.writeback and ops[-1].type != A.ARM_OP_MEM
    if mem.mem.index:
        indices = _known(get(state, mem.mem.index))
        shift = mem.shift.value if mem.shift.type else 0
        sign = -1 if mem.subtracted else 1
        addresses = frozenset(b + sign * (i << shift) & _MASK for b in bases for i in indices)
    else:
        addresses = frozenset(b + (0 if post else mem.mem.disp) & _MASK for b in bases)
    width = {A.ARM_INS_STRB: 1, A.ARM_INS_STRH: 2}.get(ins.id, 4)
    return [(frozenset(a + 4 * i & _MASK for a in addresses), width, reg) for i, reg in enumerate(data)]


def _writeback_step(ins):
    """(base register, how far a writeback moves it, or None for an unknown amount)."""
    ops = ins.operands
    if ins.id in (A.ARM_INS_STM, A.ARM_INS_STMDB, A.ARM_INS_LDM, A.ARM_INS_LDMDB):
        count = 4 * (len(ops) - 1)
        return ops[0].reg, count if ins.id in (A.ARM_INS_STM, A.ARM_INS_LDM) else -count
    mem = next((op for op in ops if op.type == A.ARM_OP_MEM), None)
    if mem is None:
        return None, None
    if mem.mem.index:
        return mem.mem.base, None
    if ops[-1].type != A.ARM_OP_MEM:        # post-index: the immediate after the address
        if ops[-1].type != A.ARM_OP_IMM:
            return mem.mem.base, None
        return mem.mem.base, -ops[-1].imm if ops[-1].subtracted else ops[-1].imm
    return mem.mem.base, mem.mem.disp


def _member_offset(image, struct, member):
    """The byte offset of ``member`` in ``struct <struct>`` from DWARF, or None (no DWARF or no single answer).

    Only types at a compilation unit's top level are read, as for the
    kernel object structs this is used for.
    """
    from elftools.elf.elffile import ELFFile

    if not getattr(image, "use_dwarf", True):
        return None
    found = set()
    with image.symbol_path.open("rb") as source:
        elf = ELFFile(source)
        if not elf.has_dwarf_info(strict=True):
            return None
        for unit in elf.get_dwarf_info(relocate_dwarf_sections=False).iter_CUs():
            for die in unit.get_top_DIE().iter_children():
                name = die.attributes.get("DW_AT_name")
                if (die.tag != "DW_TAG_structure_type" or "DW_AT_declaration" in die.attributes
                        or name is None or name.value != struct.encode()):
                    continue
                for child in die.iter_children():
                    field = child.attributes.get("DW_AT_name")
                    location = child.attributes.get("DW_AT_data_member_location")
                    if child.tag == "DW_TAG_member" and field is not None and field.value == member.encode():
                        found.add(location.value if location is not None and isinstance(location.value, int)
                                  else None)
    return found.pop() if len(found) == 1 else None


def _transfers(functions):
    """{target: [(caller entry, pc, instruction)]} for every direct call and branch out of a body."""
    found = defaultdict(list)
    for entry, _, body in functions:
        for pc, ins in body.items():
            if ins.id in (A.ARM_INS_BL, A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
                target = ins.operands[-1].imm & _MASK
                if ins.id == A.ARM_INS_BL or target not in body:
                    found[target].append((entry, pc, ins))
    return found


class Hooks:
    """Which service calls run a hook that the image may register (``hooks_at``)."""

    def __init__(self, image, kernel, functions, options):
        self.image, self.functions, self.options = image, functions, options
        self.transfers = _transfers(functions)
        self.contract = bool(options.get("referenced_indirect_targets") and options.get("immutable_literals"))
        self._named = None
        self.sites = defaultdict(set)   # hook site entry -> hook descriptions
        for setters, word, callers in _OBJECT_HOOKS.get(kernel, ()):
            entries = [entry for name in setters if (entry := _entry(image, name)) is not None]
            if any(self._may_set(entry, word) for entry in entries):
                for name in callers:
                    if (site := _entry(image, name)) is not None:
                        self.sites[site].add(setters[0])
        for owner, start, end, struct, member, setter, callers in _STATIC_OBJECTS:
            if owner == kernel and self._static_callback(start, end, struct, member):
                for name in callers:
                    if (site := _entry(image, name)) is not None:
                        self.sites[site].add(setter)
        if kernel in _WORD_HOOK_KERNELS:
            self._word_hooks()
        self.cache = {}

    def _named_values(self):
        """Code addresses that a word in the loaded image, a literal or a MOVW/MOV immediate names."""
        if self._named is None:
            named = set()
            for load in self.image.loads:
                data = self.image.data[load["p_offset"]:load["p_offset"] + load["p_filesz"]]
                named.update(int.from_bytes(data[i:i + 4], "little") & ~1 for i in range(len(data) - 3))
            for _, _, body in self.functions:
                for ins in body.values():
                    if ins.id in (A.ARM_INS_MOVW, A.ARM_INS_MOV) and ins.operands[-1].type == A.ARM_OP_IMM:
                        named.add(ins.operands[-1].imm & 0xfffe)
            self._named = named
        return self._named

    def _indirect(self, entry):
        """Whether the function at ``entry`` may be reached other than by a direct transfer."""
        if not self.contract:
            return True
        named = self._named_values()
        return entry in named or (entry & 0xfffe) in named

    def _may_set(self, entry, word):
        """Whether a call to ``entry`` may pass a non-null callback in AAPCS word ``word`` (R0-R3)."""
        if self._indirect(entry):
            return True
        for _, pc, ins in self.transfers.get(entry, ()):
            if ins.id != A.ARM_INS_BL:
                return True   # a tail branch forwards the caller's word
            known = call_arguments(self.image, pc, immutable_literals=self.options.get("immutable_literals", False),
                                   aapcs_calls=self.options.get("aapcs_calls", False), functions=self.functions,
                                   referenced_indirect_targets=self.options.get("referenced_indirect_targets",
                                                                                False))
            if known.get(f"r{word}") != 0:
                return True
        return False

    def _static_callback(self, start, end, struct, member):
        """Whether a statically defined object in [start, end) may start with a non-null callback ``member``."""
        low, high = _symbol_value(self.image, start), _symbol_value(self.image, end)
        if low is None or high is None or low >= high:
            return False
        objects = sorted({address for rows in self.image.symbols.values() for address, size, kind in rows
                          if kind == "STT_OBJECT" and size and low <= address < high})
        offset = _member_offset(self.image, struct, member)
        if offset is None or not objects or objects[0] != low:
            return True   # no layout, or bytes before the first known object
        return any(self._initial(address + offset) != 0 for address in objects)

    def _word_hooks(self):
        words = {}
        for name, rows in self.image.symbols.items():
            if name.startswith("rt_") and name.endswith("_hook"):
                for address, size, kind in rows:
                    if kind == "STT_OBJECT" and size == 4:
                        words[address] = name
        if not words:
            return
        maps = defaultdict(set)
        for name, rows in self.image.symbols.items():
            if name.partition(".")[0] in ("$a", "$d", "$t"):
                for address, _, _ in rows:
                    maps[address].add(name.partition(".")[0])
        starts = sorted(maps)
        accesses, stores = defaultdict(set), defaultdict(set)   # word -> functions
        for entry, _, body in self.functions:
            for address in _stored_words(self.image, body, maps, starts, words):
                stores[address].add(entry)
            bases = set(literal_words(self.image, body, maps, starts).values()) | _movw_movt_values(body)
            if not bases:
                continue
            # Sites: a materialized address plus any immediate the function uses.
            offsets = {0}
            for ins in body.values():
                if (ins.id in (A.ARM_INS_ADD, A.ARM_INS_ADDW, A.ARM_INS_SUB, A.ARM_INS_SUBW)
                        and ins.operands[-1].type == A.ARM_OP_IMM):
                    delta = ins.operands[-1].imm
                    offsets.add(-delta if ins.id in (A.ARM_INS_SUB, A.ARM_INS_SUBW) else delta)
                offsets.update(op.mem.disp for op in ins.operands if op.type == A.ARM_OP_MEM and not op.mem.index)
            for address in words:
                deltas = {(address - base) & _MASK for base in bases}
                deltas |= {delta - (1 << 32) for delta in deltas if delta >= 1 << 31}
                if deltas & offsets:
                    accesses[address].add(entry)
        for address, name in words.items():
            setter = _entry(self.image, name[:-len("_hook")] + "_sethook")
            registered = (self._initial(address) != 0 or setter is not None and self._may_set(setter, 0)
                          or bool(stores[address] - {setter}))
            if registered:
                for entry in accesses[address]:
                    self.sites[entry].add(name)

    def _initial(self, address):
        """The word's load-time value: 0 in a NOBITS section, its initializer otherwise, None if unknown."""
        for section in self.image.elf.iter_sections():
            if (section["sh_flags"] & 2 and section["sh_addr"] <= address
                    and address + 4 <= section["sh_addr"] + section["sh_size"]):
                if section["sh_type"] == "SHT_NOBITS":
                    return 0
                offset = address - section["sh_addr"]
                return int.from_bytes(section.data()[offset:offset + 4], "little")
        return None

    def hooks_at(self, target):
        """The hooks a call to ``target`` may run: those of every hook site it reaches by direct calls."""
        if not self.sites:
            return frozenset()
        if target in self.cache:
            return self.cache[target]
        bodies = {entry: body for entry, _, body in self.functions}
        found, seen, pending = set(), set(), [target]
        while pending:
            entry = pending.pop()
            if entry in seen:
                continue
            seen.add(entry)
            found |= self.sites.get(entry, set())
            for ins in bodies.get(entry, {}).values():
                if ins.id in (A.ARM_INS_BL, A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ):
                    dest = ins.operands[-1].imm & _MASK
                    if ins.id == A.ARM_INS_BL or dest not in bodies[entry]:
                        pending.append(dest)
        self.cache[target] = frozenset(found)
        return self.cache[target]
