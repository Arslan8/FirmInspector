"""Service calls whose effect includes an application hook that the image may register.

A notification hook runs inside the service call when the application has
set one: ThreadX's ``*_notify`` callbacks, RT-Thread's data-queue
``evt_notify`` and its object, scheduler, memory and interrupt hooks
(``RT_OBJECT_HOOK_CALL``). The hook's code is no edge of a task's call walk,
so a walk through such a call cannot be complete. These services stay
services (docs/catalog/README.md, "Notification hooks"); instead a call
whose service reaches a hook site through direct calls is marked
incomplete when the image registers that hook.

The image registers a hook unless it provably does not:

- ThreadX and the data queue keep the callback in the object, set only
  through the kernel API (the control block is opaque to the application):
  ``tx_*_notify``, and the fourth argument of ``rt_data_queue_init``. Such a
  setter registers a hook when the image calls it with a callback that is
  not proven null, or when it may be called indirectly.
- RT-Thread keeps each object, scheduler and memory hook in a static word
  ``rt_<name>_hook`` that only ``rt_<name>_sethook`` writes. The hook is
  registered when the setter may be called, or when the word's initial
  value is not null. The functions that load the word's address are its
  hook sites.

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
}
_WORD_HOOK_KERNELS = {"rtthread"}
HOOK_KERNELS = frozenset(_OBJECT_HOOKS) | _WORD_HOOK_KERNELS


def _entry(image, name):
    rows = [row for row in image.symbols.get(name, ()) if row[2] == "STT_FUNC"]
    return rows[0][0] & ~1 if len(rows) == 1 else None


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

    def _word_hooks(self):
        words = {}
        for name, rows in self.image.symbols.items():
            if not (name.startswith("rt_") and name.endswith("_hook")):
                continue
            setter = _entry(self.image, name[:-len("_hook")] + "_sethook")
            for address, size, kind in rows:
                if kind == "STT_OBJECT" and size == 4:
                    if (setter is not None and self._may_set(setter, 0)) or self._initial(address) != 0:
                        words[address] = name
        if not words:
            return
        maps = defaultdict(set)
        for name, rows in self.image.symbols.items():
            if name.partition(".")[0] in ("$a", "$d", "$t"):
                for address, _, _ in rows:
                    maps[address].add(name.partition(".")[0])
        starts = sorted(maps)
        for entry, _, body in self.functions:
            # A literal address plus any immediate offset that the function's
            # loads and stores use: GCC -O2 reaches a static word through a
            # section anchor (ldr r3, =anchor; ldr r2, [r3, #12]).
            bases = set(literal_words(self.image, body, maps, starts).values())
            offsets = {0} | {op.mem.disp for ins in body.values() for op in ins.operands
                             if op.type == A.ARM_OP_MEM and not op.mem.index}
            for address, name in words.items():
                if any((address - base) & _MASK in offsets for base in bases):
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
