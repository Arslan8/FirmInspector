# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PSecLab. Adapted from FastDyn for FirmBOLT.
"""Guest-call expansion boundaries for FreeRTOS task regions."""

from collections import defaultdict
from collections.abc import Set
from enum import Enum
from pathlib import PurePath
import re

from capstone import arm as A

from .image import GuestImage, thumb_decoder


class ExpansionAction(str, Enum):
    INLINE = "inline"
    SHARED = "shared"
    PUBLIC = "public"


# FreeRTOS API naming conventions. Internal scheduler routines reached by
# ordinary calls from these entry points execute in the public kernel body.
_KERNEL_API = re.compile(
    r"^(?:(?:MPU_|FreeRTOS_)?(?:x|v|u|e|ux|ul|us|uc|pc|pv|px)"
    r"(?:Queue|Semaphore|Task|Timer|EventGroup|StreamBuffer|MessageBuffer|CoRoutine|List|Port)[A-Z]"
    r"|port(?:YIELD|ENTER|EXIT))")
_SCHEDULER = {"vTaskSwitchContext", "xTaskIncrementTick", "vTaskStartScheduler",
              "xPortStartScheduler", "prvPortStartFirstTask", "prvIdleTask", "prvTimerTask",
              "prvSelectHighestPriorityTask", "prvAddCurrentTaskToDelayedList"}
_ISR = re.compile(r"(?:_Handler|IRQHandler|ISR|FromISR)$|^(?:xPortPendSVHandler|"
                  r"xPortSysTickHandler|vPortSVCHandler)$")

_KERNEL_SOURCES = {"tasks.c", "queue.c", "port.c", "portasm.c", "list.c", "timers.c",
                   "stream_buffer.c", "event_groups.c", "croutine.c", "mpu_wrappers.c",
                   "mpu_wrappers_v2.c", *(f"heap_{n}.c" for n in range(1, 6))}


class TaskBoundaries:
    """Classify code using ELF symbols, direct veneers and visible exception reachability.

    SHARED identifies kernel routines whose public implementation remains
    available. PUBLIC marks unresolved, scheduler and exception-visible entries.
    """

    def __init__(self, image: GuestImage):
        self.image = image
        self._local_sources = {entry: PurePath(path).name.lower()
                               for entry, path in image.local_function_sources}
        self.names = defaultdict(set)
        for func in image.funcs:
            self.names[func.start].add(func.name.split(".", 1)[0])
        self._ranges = image.code_ranges()
        self._resolved = {}
        self._classes = {}
        # A FromISR API may exist without an installed interrupt caller. Keep
        # its entry public, but only propagate IRQ visibility from actual
        # vector entries or named handlers, not from the API's spelling.
        handlers = sorted((pc, names) for pc, names in self.names.items()
                          if any(_ISR.search(n) and not n.endswith("FromISR") for n in names))
        self._exception_visible = self._reached([*image.exception_entries, *(pc for pc, _ in handlers)])
        # For weighting, the reset handler is boot code, not an exception:
        # what only it reaches runs once, before the scheduler starts. It
        # stays PUBLIC for rewriting (``classify``).
        self._weighting_visible = self._reached([
            *image.exception_entries, *(pc for pc, names in handlers if names != {"Reset_Handler"})])

    def _reached(self, pending):
        """Function starts reached by direct calls and branches from ``pending``."""
        visible, seen = set(), set()
        pending = list(pending)
        while pending:
            pc = pending.pop()
            if pc in seen:
                continue
            seen.add(pc)
            func = self._body(pc)
            if func is None or func.start in visible:
                continue
            visible.add(func.start)
            for lo, hi in self._ranges:
                lo, hi = max(lo, func.start), min(hi, func.end)
                if hi <= lo:
                    continue
                for insn in thumb_decoder().disasm(self.image.read(lo, hi - lo) or b"", lo):
                    if insn.id in (A.ARM_INS_B, A.ARM_INS_BL, A.ARM_INS_BLX) and (
                            insn.operands and insn.operands[0].type == A.ARM_OP_IMM):
                        dst = insn.operands[0].imm & 0xfffffffe
                        if not func.start <= dst < func.end:
                            pending.append(dst)
        return visible

    def _body(self, pc):
        if pc in self._resolved:
            return self._resolved[pc]
        start, seen = pc, set()
        while pc not in seen:
            seen.add(pc)
            func = self.image.func_at(pc)
            if func and func.start != pc:
                break
            if not any(lo <= pc < hi for lo, hi in self._ranges):
                func = None
                break
            raw = self.image.read(pc, 4) or self.image.read(pc, 2) or b""
            insn = next(thumb_decoder().disasm(raw, pc, count=1), None)
            if not (insn and insn.id == A.ARM_INS_B and insn.cc in (A.ARM_CC_AL, A.ARM_CC_INVALID)
                    and insn.operands and insn.operands[0].type == A.ARM_OP_IMM):
                break
            dst = insn.operands[0].imm & 0xfffffffe
            if func and func.start <= dst < func.end:
                break
            pc = dst
        else:
            func = None
        self._resolved[start] = func
        return func

    def classify(self, pc: int, *, weighting: bool = False) -> ExpansionAction:
        """The expansion boundary at ``pc``. ``weighting`` treats the reset
        handler's callees as boot code, for execution weights only."""
        if (pc, weighting) in self._classes:
            return self._classes[pc, weighting]
        visible = self._weighting_visible if weighting else self._exception_visible
        result = self._classify(self.image.func_at(pc), self._body(pc), visible)
        self._classes[pc, weighting] = result
        return result

    def kernel_code(self, pc: int) -> bool:
        """Kernel or port code, by FreeRTOS naming or kernel source file (weighting only)."""
        func = self._body(pc)
        if func is None:
            return False
        origin = self.image.origin(func.start)
        starts = [func.start, *([origin[1]] if origin and origin[1] is not None else [])]
        names = set().union(*(self.names.get(start, set()) for start in starts))
        return bool(names & _SCHEDULER or any(_KERNEL_API.match(n) for n in names)
                    or any(self._local_sources.get(start) in _KERNEL_SOURCES for start in starts))

    def _classify(self, owner, func, visible) -> ExpansionAction:
        origin = self.image.origin(func.start) if func else None
        if origin is not None and func.start not in visible:
            # An RTOS-stage copy keeps its original's boundary (a SHARED kernel
            # routine stays SHARED), and so does an adapter that stands for an
            # API; other newly emitted bodies are ordinary code. The original
            # itself is classified without veneer resolution, since its first
            # instruction may now branch to the copy.
            kind, original = origin
            if kind not in ("copy", "adapter"):
                return ExpansionAction.INLINE
            twin = self.image.func_at(original) if original is not None else None
            if twin is None or twin.start != original or self.image.origin(original) is not None:
                return ExpansionAction.PUBLIC
            return self._classify(twin, twin, visible)
        names = self.names.get(owner.start, set()) if owner else set()
        if func:
            names = names | self.names[func.start]
        if (not func or func.start in visible or names & _SCHEDULER
                or any(_ISR.search(n) for n in names)):
            return ExpansionAction.PUBLIC
        if (any(_KERNEL_API.match(n) for n in names)
                or any(f and self._local_sources.get(f.start) in _KERNEL_SOURCES for f in (owner, func))):
            return ExpansionAction.SHARED
        return ExpansionAction.INLINE

    def classify_task_source(self, pc: int, registered_entries: Set[int], *,
                             weighting: bool = False) -> ExpansionAction:
        """A registered, file-local application worker can use an API-like name.

        Only decides if the worker may nominate its loop calls. The existing
        classification still applies to every destination and to ISR-visible code.
        """
        owner = self.image.func_at(pc)
        origin = self.image.origin(owner.start) if owner else None
        if origin is not None and origin[0] == "copy" and origin[1] in registered_entries:
            return self.classify_task_source(origin[1], registered_entries, weighting=weighting)
        action = self.classify(pc, weighting=weighting)
        if action is not ExpansionAction.SHARED:
            return action
        if owner is None or owner.start not in registered_entries or self._body(owner.start) != owner:
            return action
        source = self._local_sources.get(owner.start, "")
        if source.endswith(".c") and source not in _KERNEL_SOURCES:
            return ExpansionAction.INLINE
        return action
