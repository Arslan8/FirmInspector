# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PSecLab. Adapted from FastDyn.
"""Recognize task loops from Thumb control flow and FreeRTOS creation sites.

Calls may block; a persistent loop describes the normal-return graph and is
not a guarantee of future execution. These facts affect selection only.
"""
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass

from capstone import arm as A

from .cfg import predicated, semihosting_call
from .instances import Program, RtosInstances, TERMINATE, GlobalValue, StackValue, transfer_state, value_states


# Routines that start the scheduler. A call to one never returns to its
# caller, but execution continues in the tasks: it is not a dead end.
SCHEDULER_STARTS = frozenset({"vTaskStartScheduler", "xPortStartScheduler", "prvPortStartFirstTask",
                              "vPortStartFirstTask"})
# Routines that never return by their documented contract. With the
# scheduler starts, they seed the noreturn inference (an estimate: a failed
# vTaskStartScheduler does return, after an assertion).
NORETURN_NAMES = frozenset({*SCHEDULER_STARTS, "prvTaskExitError", *(TERMINATE - {"vTaskDelete"})})
# Trip estimates where no loop bound is recognized.
INNER_LOOP_TRIPS = 32
PERSISTENT_LOOP_TRIPS = 4096
_INDUCTION_STEP = 16
_EFFECTS = frozenset({A.ARM_INS_BL, A.ARM_INS_BLX, A.ARM_INS_SVC, A.ARM_INS_PUSH, A.ARM_INS_WFI, A.ARM_INS_WFE})


def base_name(name):
    """A symbol without its compiler clone suffix (``.constprop.0``, ``.part.0``, ...)."""
    return name.split(".", 1)[0]


class ControlExits:
    """Which functions return, which never do, and which of those are dead ends.

    ``noreturn`` is the complement of the least fixed point of "may return":
    a function may return if a reachable path reaches a return, an unknown
    indirect exit or a tail call to a function that may return, where a call
    to a function that cannot return does not fall through. Breakpoints
    (except semihosting) and undefined encodings do not return. A noreturn
    function that (transitively) starts the scheduler is a continuation into
    the tasks; every other noreturn function is a dead end (an assertion, a
    benchmark's finish routine, a spin loop). Weighting only: nothing here
    authorizes a rewrite.
    """

    def __init__(self, program):
        self.program = program
        self._flows = {}
        names = {start: base_name(func.name) for start, func in program.funcs.items()}
        self.names = names
        may_return = dict.fromkeys(sorted(program.funcs), False)
        changed = True
        while changed:
            changed = False
            for start in may_return:
                if may_return[start] or names[start] in NORETURN_NAMES:
                    continue
                if self._reaches_return(start, may_return):
                    may_return[start] = changed = True
        self.noreturn = frozenset(s for s, returns in may_return.items() if not returns)
        starts = {s for s in self.noreturn if names[s] in SCHEDULER_STARTS}
        changed = True
        while changed:
            changed = False
            for s in sorted(self.noreturn - starts):
                if any(c in starts for c in program.calls[s].values()):
                    starts.add(s)
                    changed = True
        self.continuations = frozenset(starts)
        # A dead end is a noreturn function that every path from its entry
        # ends in a dead end; a task function that loops forever is not one.
        dead = set(self.noreturn - self.continuations)
        changed = True
        while changed:
            changed = False
            self.dead_ends = frozenset(dead)
            for start in sorted(dead):
                if start not in self.doomed(start):
                    dead.discard(start)
                    changed = True
        self.dead_ends = frozenset(dead)
        # A dying function never returns and every path from its entry,
        # through any loops, ends in a dead end or a dying call: it ends the
        # program (a finish routine that formats its result first). A
        # function that loops forever doing work (a task) is not dying.
        dying = set(self.noreturn - self.continuations)
        changed = True
        while changed:
            changed = False
            self.dying_functions = frozenset(dying)
            for start in sorted(dying):
                if start not in self.dying(start):
                    dying.discard(start)
                    changed = True
        self.dying_functions = frozenset(dying)
        # A finishing function ends the program after bounded work: it is a
        # dead end, or dying with no loop that calls (a finish routine that
        # formats its result). A dying function whose loops call (a task, a
        # benchmark driver) does the program's work and is not one.
        self.finishing = frozenset(self.dead_ends | {s for s in dying if not self._calling_loop(s)})

    def _calling_loop(self, start):
        # Edges without the fall-through of a call that cannot return: the
        # code after ``bl minimal_finish`` is no back edge of a loop.
        insns, edges = self.flow(start)
        succ = {pc: tuple(d for d in self.successors(start, pc) if d in edges) for pc in edges}
        return any(insns[pc].id in (A.ARM_INS_BL, A.ARM_INS_BLX, A.ARM_INS_SVC)
                   for cycle in _cycles(set(succ), succ) for pc in cycle)

    def dying(self, start, *, returns_are_dead=False):
        """PCs of ``start`` from which every path, through any loops, ends the program.

        Each path ends in a dead end, a dying call or (with
        ``returns_are_dead``) a return, and never in a loop that calls or
        stores forever. Branch weights treat such a side as taken once.
        """
        insns, edges = self.flow(start)
        calls = self.program.calls[start]
        succ = {pc: self.successors(start, pc) for pc in edges}
        dying = getattr(self, "dying_functions", self.noreturn - self.continuations)
        dead, live = set(), set()
        for pc, dsts in succ.items():
            insn = insns[pc]
            callee = calls.get(pc)
            if callee in dying and insn.id in (A.ARM_INS_BL, A.ARM_INS_B) and not predicated(insn):
                dead.add(pc)
            elif insn.id == A.ARM_INS_UDF or (insn.id == A.ARM_INS_BKPT and not semihosting_call(insn)):
                dead.add(pc)
            elif not dsts or any(d not in succ for d in dsts):
                if not (returns_are_dead and callee is None and insn.id != A.ARM_INS_BL):
                    live.add(pc)
                elif any(d is not None and d not in succ for d in dsts):
                    live.add(pc)
                else:
                    dead.add(pc)
        preds = defaultdict(set)
        for pc, dsts in succ.items():
            for dst in dsts:
                if dst in succ:
                    preds[dst].add(pc)

        def closure(seeds, within):
            found, todo = set(seeds), list(seeds)
            while todo:
                pc = todo.pop()
                for p in (preds[pc] & within) - found:
                    found.add(p)
                    todo.append(p)
            return found

        everything = set(succ)
        closed = everything - closure(live | dead, everything)
        # A cycle that no path leaves (a terminal strongly connected
        # component) keeps the program alive only if it calls or stores (a
        # task loop); a spin loop after a finish ends it. A loop that exits
        # (formatting a result) and code before a cycle are alive only through
        # what they reach.
        for cycle in _cycles(closed, succ):
            if all(d in cycle for pc in cycle for d in succ[pc]) and any(
                    insns[pc].id in _EFFECTS or insns[pc].mnemonic.startswith(("str", "stm")) for pc in cycle):
                live |= cycle
        return frozenset(everything - closure(live - dead, everything - dead))

    def flow(self, start):
        """(instructions, reachable edges) of the function at ``start``."""
        if start not in self._flows:
            func = self.program.funcs[start]
            insns = self.program.decode(func)
            edges, _, _ = self.program.cfg(func, insns)
            self._flows[start] = insns, edges
        return self._flows[start]

    def successors(self, start, pc, noreturn=None):
        """The edges at ``pc`` without the fall-through of a call that cannot return."""
        insns, edges = self.flow(start)
        noreturn = self.noreturn if noreturn is None else noreturn
        insn = insns[pc]
        callee = self.program.calls[start].get(pc)
        if insn.id == A.ARM_INS_BL and callee in noreturn:
            return tuple(d for d in edges[pc] if d != pc + insn.size)
        return edges[pc]

    def _reaches_return(self, start, may_return):
        insns, edges = self.flow(start)
        noreturn = {s for s, returns in may_return.items() if not returns}
        seen, todo = set(), [start]
        while todo:
            pc = todo.pop()
            if pc in seen or pc not in edges:
                continue
            seen.add(pc)
            insn = insns[pc]
            callee = self.program.calls[start].get(pc)
            if insn.id == A.ARM_INS_B and callee is not None and callee != start:
                if may_return.get(callee, True):
                    return True
                continue
            for dst in self.successors(start, pc, noreturn):
                if dst is not None:
                    todo.append(dst)
                elif insn.id not in (A.ARM_INS_BL, A.ARM_INS_UDF, A.ARM_INS_BKPT):
                    return True
        return False

    def doomed(self, start, *, returns_are_dead=False, finishing=False):
        """PCs of ``start`` from which every path ends in a dead end without a cycle (cold code).

        A dead end is a call or tail call to a dead-end function (with
        ``finishing``, to a finishing function: ``finishing``), an undefined
        or breakpoint instruction (except semihosting), a spin loop (a cycle
        that no path leaves and that calls and stores nothing) and, with
        ``returns_are_dead`` (a task function, which must never return), a
        return.
        """
        insns, edges = self.flow(start)
        calls = self.program.calls[start]
        succ = {pc: self.successors(start, pc) for pc in edges}
        dead = set()
        for pc, dsts in succ.items():
            insn = insns[pc]
            callee = calls.get(pc)
            if callee in (self.finishing if finishing else self.dead_ends) and \
                    insn.id in (A.ARM_INS_BL, A.ARM_INS_B) and not predicated(insn):
                dead.add(pc)
            elif None in dsts and len(dsts) == 1 and (
                    insn.id == A.ARM_INS_UDF or (insn.id == A.ARM_INS_BKPT and not semihosting_call(insn))
                    or (returns_are_dead and insn.id not in (A.ARM_INS_BL,) and callee is None)):
                dead.add(pc)
        preds = defaultdict(set)
        for pc, dsts in succ.items():
            for dst in dsts:
                if dst in succ:
                    preds[dst].add(pc)

        def closure(seeds, within):
            found, todo = set(seeds), list(seeds)
            while todo:
                pc = todo.pop()
                for p in (preds[pc] & within) - found:
                    found.add(p)
                    todo.append(p)
            return found

        # A spin loop: PCs that reach no exit and no call, store or
        # supervisor call (a persistent task loop does reach those).
        # A return, an unknown exit or a branch out of the function (a tail call) leaves it.
        exits = {pc for pc, dsts in succ.items() if not dsts or any(d not in succ for d in dsts)} | dead
        closed = set(succ) - closure(exits, set(succ))
        effects = {pc for pc in closed if insns[pc].id in _EFFECTS or insns[pc].mnemonic.startswith(("str", "stm"))}
        dead |= closed - closure(effects, closed)
        queue = deque(dead)
        while queue:
            dst = queue.popleft()
            for pc in preds[dst] - dead:
                if all(d in dead for d in succ[pc]):
                    dead.add(pc)
                    queue.append(pc)
        return frozenset(dead)


def _cycles(nodes, succ):
    """The strongly connected components of ``succ`` within ``nodes`` that contain a cycle."""
    index, low, stack, on, found = {}, {}, [], set(), []
    counter = 0
    for root in sorted(nodes):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on.add(root)
        work = [(root, iter(sorted(d for d in succ[root] if d in nodes)))]
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(sorted(d for d in succ[nxt] if d in nodes))))
                    advanced = True
                    break
                if nxt in on:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                component = set()
                while True:
                    member = stack.pop()
                    on.discard(member)
                    component.add(member)
                    if member == node:
                        break
                if len(component) > 1 or node in succ[node]:
                    found.append(component)
    return found


_MAX_BOUND = 1 << 20


def _bound_value(image, value):
    """A loop bound: a constant, or the initial value of a word in loaded data.

    A value inside a loaded segment is taken for an address (a pointer loop),
    and a count above 2**20 for something other than a trip count.
    """
    if isinstance(value, GlobalValue):
        raw = image.read(value.address, 4)
        value = int.from_bytes(raw, "little") if raw is not None else None
    if not isinstance(value, int) or not 2 <= value <= _MAX_BOUND:
        return None
    if any(base <= value < base + len(data) for base, data in image.segments):
        return None
    return value


def trip_bound(program, insns, edges, body, states):
    """The static trip count of the natural loop ``body``, if an induction compare bounds it.

    The exit test is a compare between a value that is fixed across the loop
    (an immediate, a constant or a loaded data word, read at its initial
    value) and an induction variable: a register, or a frame slot, that the
    loop steps by a small immediate. A count-down loop (``subs r, #k`` then a
    branch on the flags) is bounded by the register's value on entry. This is
    an estimate for weighting only.
    """
    image = program.image
    previous = {i.address + i.size: i for i in insns.values()}

    def slot(pc, mem):
        # A frame slot by its offset from the entry SP, whichever base names it.
        base = states.get(pc, {}).get(mem.base)
        return base.offset + mem.disp if isinstance(base, StackValue) and not mem.index else None

    # Frame slots whose address the function forms: a callee may write them.
    escaped = set()
    for pc, insn in insns.items():
        ops = insn.operands
        if (insn.id in (A.ARM_INS_ADD, A.ARM_INS_SUB, A.ARM_INS_ADDW, A.ARM_INS_SUBW, A.ARM_INS_MOV)
                and ops and ops[0].type == A.ARM_OP_REG and ops[0].reg != A.ARM_REG_SP
                and any(op.type == A.ARM_OP_REG and op.reg in (A.ARM_REG_SP, A.ARM_REG_R7) for op in ops[1:])):
            escaped.add(pc)

    def fixed_slot_value(pc, mem):
        # The only store to a slot whose address is never formed, made before the loop.
        offset = slot(pc, mem)
        if offset is None:
            return None
        stores = [(p, i) for p, i in insns.items() if p in states and i.id == A.ARM_INS_STR
                  and i.operands[1].type == A.ARM_OP_MEM and slot(p, i.operands[1].mem) == offset]
        formed = [p for p in escaped if p in states and isinstance(
            transfer_state(image, insns[p], states[p], False).get(insns[p].operands[0].reg), StackValue)
            and transfer_state(image, insns[p], states[p], False)[insns[p].operands[0].reg].offset == offset]
        if len(stores) != 1 or formed or stores[0][0] in body:
            return None
        p, i = stores[0]
        return states[p].get(i.operands[0].reg)

    steps_regs, steps_slots = set(), set()
    for pc in body:
        insn = insns[pc]
        ops = insn.operands
        if (insn.id in (A.ARM_INS_ADD, A.ARM_INS_SUB, A.ARM_INS_ADDW, A.ARM_INS_SUBW) and len(ops) in (2, 3)
                and ops[-1].type == A.ARM_OP_IMM and 0 < ops[-1].imm <= _INDUCTION_STEP
                and ops[0].type == A.ARM_OP_REG and (len(ops) == 2 or ops[1].reg == ops[0].reg)):
            steps_regs.add(ops[0].reg)
            nxt = insns.get(pc + insn.size)
            if nxt is not None and nxt.id == A.ARM_INS_STR and nxt.operands[0].reg == ops[0].reg and \
                    nxt.operands[1].type == A.ARM_OP_MEM:
                steps_slots.add(slot(nxt.address, nxt.operands[1].mem))
    bounds = []
    for pc in sorted(body):
        insn = insns[pc]
        if insn.id not in (A.ARM_INS_B, A.ARM_INS_CBZ, A.ARM_INS_CBNZ) or not predicated(insn):
            continue
        if not any(d not in body for d in edges[pc] if d is not None):
            continue
        test = previous.get(pc)
        if test is None or test.address not in body:
            continue
        if test.id == A.ARM_INS_CMP and len(test.operands) == 2:
            state = states.get(test.address, {})
            fixed, varying = None, None
            # The two instructions before the compare may load its operands.
            loads = {}
            for p in (test.address, getattr(previous.get(test.address), "address", None)):
                load = previous.get(p) if p is not None else None
                if (load is not None and load.address in body and load.id == A.ARM_INS_LDR
                        and load.operands[1].type == A.ARM_OP_MEM):
                    loads.setdefault(load.operands[0].reg, load)
            for op in test.operands:
                value = op.imm if op.type == A.ARM_OP_IMM else state.get(op.reg) if op.type == A.ARM_OP_REG else None
                if value is None and op.type == A.ARM_OP_REG and op.reg in loads:
                    load = loads[op.reg]
                    value = fixed_slot_value(load.address, load.operands[1].mem)
                if _bound_value(image, value) is not None:
                    fixed = _bound_value(image, value)
                elif op.type == A.ARM_OP_REG:
                    varying = op.reg
            if fixed is None or varying is None:
                continue
            if varying in loads:
                induction = slot(loads[varying].address, loads[varying].operands[1].mem) in steps_slots
            else:
                induction = varying in steps_regs
            if induction:
                bounds.append(fixed)
        elif test.id in (A.ARM_INS_SUB,) and test.update_flags and test.operands[-1].type == A.ARM_OP_IMM \
                and test.operands[-1].imm == 1:
            # Count-down: the register's value where the loop is entered.
            reg = test.operands[0].reg
            outside = [p for p in edges if p not in body and any(d in body for d in edges[p] if d is not None)]
            values = {_bound_value(image, states.get(p, {}).get(reg)) for p in outside
                      if not insns[p].regs_access()[1] or reg not in insns[p].regs_access()[1]}
            if len(values) == 1 and None not in values:
                bounds.append(values.pop())
    return max(bounds) if bounds else None


@dataclass
class TaskLoops:
    call_pcs: frozenset[int]
    instruction_pcs: frozenset[int]
    registrations: list[dict]
    tasks: list[dict]
    objects: list[dict]
    uses: list[dict]
    handle_stores: list[dict]

    def report(self) -> dict:
        return {"discovery": "thumb_argument_flow_or_explicit_entry",
                "loop_rule": "dominating header with closed or classified terminal exits",
                "call_model": "direct and indirect calls may block; normal return resumes at fallthrough",
                "registrations": self.registrations, "tasks": self.tasks,
                "objects": self.objects, "handle_uses": self.uses, "handle_stores": self.handle_stores,
                "selected_call_sites": len(self.call_pcs),
                "selected_instructions": len(self.instruction_pcs)}


def _components(edges, predecessors):
    """Iterative Kosaraju pass, including very large task bodies."""
    order, seen = [], set()
    for root in edges:
        todo = [(root, False)]
        while todo:
            pc, finish = todo.pop()
            if finish:
                order.append(pc)
            elif pc not in seen:
                seen.add(pc)
                todo.append((pc, True))
                todo.extend((v, False) for v in edges[pc] if v in edges and v not in seen)
    seen.clear()
    for root in reversed(order):
        if root in seen:
            continue
        comp, todo = set(), [root]
        seen.add(root)
        while todo:
            pc = todo.pop()
            comp.add(pc)
            for pred in predecessors[pc]:
                if pred not in seen:
                    seen.add(pred)
                    todo.append(pred)
        yield comp


def _natural_loops(edges, pred, entry):
    """Immediate dominators in reverse postorder, then predecessor closure of backedges."""
    if entry not in edges:
        return {}
    seen, post = set(), []
    todo = [(entry, False)]
    while todo:
        pc, finish = todo.pop()
        if finish:
            post.append(pc)
        elif pc not in seen:
            seen.add(pc)
            todo.append((pc, True))
            todo.extend((v, False) for v in edges[pc] if v in edges and v not in seen)
    order = list(reversed(post))
    rank = {pc: i for i, pc in enumerate(order)}
    idom = {entry: entry}

    def intersect(a, b):
        while a != b:
            if rank[a] > rank[b]:
                a = idom[a]
            else:
                b = idom[b]
        return a

    changed = True
    while changed:
        changed = False
        for pc in order[1:]:
            parents = (v for v in pred[pc] if v in idom)
            parent = next(parents)
            for other in parents:
                parent = intersect(parent, other)
            if idom.get(pc) != parent:
                idom[pc] = parent
                changed = True

    headers = defaultdict(set)
    for tail, dsts in edges.items():
        for header in dsts:
            if header in rank and rank[header] <= rank[tail] and intersect(tail, header) == header:
                headers[header].add(tail)
    loops = {}
    for header, tails in headers.items():
        body = {header}
        todo = list(tails)
        while todo:
            pc = todo.pop()
            if pc not in body:
                body.add(pc)
                todo.extend(pred[pc] - body)
        loops[header] = body
    return loops


def analyze_task(program, func, include_terminal, control=None):
    """Classify the natural loops of a task function.

    With ``control`` (a ``ControlExits``), a loop whose every exit ends the
    program (``ControlExits.dying``, by the rule that a task function never
    returns) is a counted task loop (``persistent_with_dead_end_exit``): it is selected, with its
    trip estimate (``trips``, ``trip_source``). That classification weights
    only.
    """
    insns = program.decode(func)
    edges, pred, tables = program.cfg(func, insns)
    doomed = (control.doomed(func.start, returns_are_dead=True, finishing=True) if control is not None
              else frozenset())
    terminal = set()
    if any(program.api.get(pc) in TERMINATE for pc in edges):
        states = value_states(program, func, insns, edges)
        for pc in edges:
            name = program.api.get(pc)
            if (name in TERMINATE and not predicated(insns[pc]) and
                    (name != "vTaskDelete" or states[pc].get(A.ARM_REG_R0) == 0)):
                terminal.add(pc)

    # Remove a spurious normal-return path from an established noreturn call.
    if terminal:
        todo, live = [func.start], {}
        while todo:
            pc = todo.pop()
            if pc in edges and pc not in live:
                live[pc] = () if pc in terminal else edges[pc]
                todo.extend(live[pc])
        edges = live
        pred = defaultdict(set)
        for pc, dsts in edges.items():
            for dst in dsts:
                if dst in edges:
                    pred[dst].add(pc)

    # Least fixed point: an exit's reachable cleanup must terminate on *every*
    # modeled path. An unrelated loop, unknown exit or ordinary return fails.
    leads_to_terminal = set(terminal) & edges.keys()
    queue = deque(leads_to_terminal)
    while queue:
        dst = queue.popleft()
        for pc in pred[dst] - leads_to_terminal:
            if all(n in leads_to_terminal for n in edges[pc]):
                leads_to_terminal.add(pc)
                queue.append(pc)

    selected, calls, cycles, states = set(), set(), [], None
    for header, body in sorted(_natural_loops(edges, pred, func.start).items()):
        exits = {dst for pc in body for dst in edges[pc] if dst not in body}
        if not exits:
            cls = "persistent_strong"
        elif exits <= leads_to_terminal:
            cls = "persistent_with_terminal_exit"
        elif doomed and None not in exits and exits <= doomed:
            cls = "persistent_with_dead_end_exit"
        else:
            cls = None
        admitted = cls == "persistent_strong" or (include_terminal and cls is not None)
        sites = sorted(pc for pc in body if insns[pc].id == A.ARM_INS_BL)
        if admitted:
            selected.update(body)
            calls.update(sites)
        cleanup, todo = set(), list(exits & leads_to_terminal)
        while todo:
            pc = todo.pop()
            if pc not in cleanup:
                cleanup.add(pc)
                todo.extend(edges[pc])
        cycles.append({
            "header": hex(header), "entries": [hex(header)],
            "classification": cls, "status": "selected" if admitted else "cycle_has_exit",
            "instructions": len(body), "instruction_pcs": list(map(hex, sorted(body))),
            "direct_call_pcs": list(map(hex, sites)), "terminal_pcs": list(map(hex, sorted(cleanup))),
            "outgoing": [hex(dst) for dst in sorted(exits - {None})]
                        + (["unknown_or_termination"] if None in exits else []),
        })
        if control is not None:
            if states is None:
                states = value_states(program, func, insns, edges)
            bound = trip_bound(program, insns, edges, body, states)
            persistent = cls is not None
            cycles[-1].update(trips=bound or (PERSISTENT_LOOP_TRIPS if persistent else INNER_LOOP_TRIPS),
                              trip_source="loop_bound" if bound else "persistent_scale" if persistent
                              else "inner_scale")
    for comp in _components(edges, pred):
        entries = sorted(pc for pc in comp if pc == func.start or pred[pc] - comp)
        if len(entries) > 1:
            cycles.append({"status": "multiple_entry_cycle", "classification": None,
                           "entries": list(map(hex, entries)), "instructions": len(comp)})
    return selected, calls, {"name": func.name, "entry": hex(func.start),
                             "reachable_instructions": len(edges),
                             "status": "selected" if selected else "no_closed_task_loop",
                             "cycles": cycles, "jump_tables": {
                                 hex(k): list(map(hex, v)) for k, v in tables.items() if k in edges}}


def analyze_task_loops(program: Program, instances: RtosInstances, task_entries: Iterable[str | int] = (), *,
                       include_terminal: bool = False) -> TaskLoops:
    """Select recurring loops using the supplied registration and object recovery."""
    roots = {t.entry for t in instances.task_instances}
    registrations = list(instances.registrations)
    for entry in task_entries:
        if entry in program.names:
            matches = {program.body(pc) for pc in program.names[entry]}
        else:
            try:
                pc = int(entry, 0) if isinstance(entry, str) else entry
                matches = {program.body(pc)}
            except (TypeError, ValueError):
                matches = set()
        matches.discard(None)
        row = {"explicit_entry": entry, "status": "unknown_or_ambiguous_task_entry"}
        if len(matches) == 1:
            root = next(iter(matches))
            roots.add(root)
            row.update(status="resolved", entry=hex(root))
        registrations.append(row)
    all_insns, all_calls, tasks = set(), set(), []
    for root in sorted(roots):
        insns, calls, report = analyze_task(program, program.funcs[root], include_terminal)
        all_insns.update(insns)
        all_calls.update(calls)
        tasks.append(report)
    return TaskLoops(frozenset(all_calls), frozenset(all_insns), registrations, tasks,
                     instances.objects, instances.uses, instances.handle_stores)
