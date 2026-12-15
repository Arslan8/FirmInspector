"""Propagate Thumb argument words through direct calls reached from a particular entry."""

from collections import defaultdict, deque

from capstone import arm as A

from ..freertos.caller_facts import (
    thumb_region_complete, computed_jump, _entry_points, incoming_states, it_members, literal_words, _meet, call_jump_tables,
    _refined_step, _step,
)
from ..freertos.literals import direct_services_kernel


class CallContexts:
    def __init__(self, image, functions, options, edges):
        self.image = image
        self.functions = functions
        self.by_entry = defaultdict(list)
        for entry, size, body in functions:
            self.by_entry[entry].append((size, body))
        self.immutable_literals = options.get("immutable_literals", False)
        self.aapcs_calls = options.get("aapcs_calls", False)
        self.stack_arguments = options.get("aapcs_stack_arguments", False)
        self.referenced_indirect_targets = options.get("referenced_indirect_targets", False)
        self.edges = edges
        # Catalog train 2's transfer for the six direct-services kernels only.
        self.transfer = _refined_step if direct_services_kernel(image) else _step
        self._mapping = None
        self._programs = {}

    def _program(self, owner):
        if owner in self._programs:
            return self._programs[owner]
        if self._mapping is None:
            points, maps, branches = _entry_points(self.image, self.functions, immutable_literals=self.immutable_literals)
            self._mapping = points, maps, branches, sorted(maps)
        points, maps, branches, starts = self._mapping
        program = None
        if len(self.by_entry[owner]) == 1:
            size, body = self.by_entry[owner][0]
            it = it_members(body)
            tables = call_jump_tables(self.image, body, points, branches, maps, starts, it) if self.immutable_literals else {}
            if (owner in body and thumb_region_complete(owner, size, body, maps, starts)
                    and not any(computed_jump(ins) and pc not in tables for pc, ins in body.items())):
                literals = literal_words(self.image, body, maps, starts) if self.immutable_literals else {}
                program = body, it, tables, literals
        self._programs[owner] = program
        return program

    def calls(self, owner, inputs, sites):
        """Words before each reachable site on paths starting at this function entry."""
        program = self._program(owner)
        if program is None:
            return {pc: {} for pc in sites}
        body, it, tables, literals = program
        regs = {A.ARM_REG_R0 + i: value for i, value in inputs.items() if i < 4}
        stack = {(i - 4) * 4: value for i, value in inputs.items() if i >= 4}
        states = incoming_states(body, {owner}, {}, it, tables, literals, entry_binding=(owner, regs),
                                  entry_stack=stack, aapcs_calls=self.aapcs_calls, transfer=self.transfer)
        calls = {}
        for pc in sites:
            if pc not in states:
                continue
            registers, slots = states[pc]
            words = {}
            if pc not in it and body[pc].cc in (A.ARM_CC_AL, A.ARM_CC_INVALID):
                words = {r - A.ARM_REG_R0: v for r, v in registers.items() if A.ARM_REG_R0 <= r <= A.ARM_REG_R3}
                if self.stack_arguments:
                    words.update({4 + offset // 4: v for offset, v in slots.items() if offset >= 0})
            calls[pc] = words
        return calls

    def walk(self, root, inputs, observed, *, owners=None, terminal_edges=()):
        """Meet inputs from all direct paths in this context, including cycles.

        A newly discovered path can only discard an existing binding. Revisit
        its callee until every reachable edge agrees on the remaining words.
        """
        entries = {root: inputs}
        pending = deque([root])
        queued = {root}
        evidence = {}
        while pending:
            owner = pending.popleft()
            queued.remove(owner)
            edges = self.edges.get(owner, {})
            sites = observed.get(owner, {})
            values = self.calls(owner, entries[owner], set(edges) | set(sites)) if edges or sites else {}
            for pc in sites:
                if pc in values:
                    evidence[pc] = values[pc]
            for pc, dest in edges.items():
                if pc not in values or pc in terminal_edges or (owners is not None and dest not in owners):
                    continue
                words = values[pc]
                if dest in entries:
                    words = _meet(entries[dest], words)
                    if words == entries[dest]:
                        continue
                entries[dest] = words
                if dest not in queued:
                    pending.append(dest)
                    queued.add(dest)
        return evidence, entries.keys()
