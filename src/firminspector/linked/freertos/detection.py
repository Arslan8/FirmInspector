"""Recognize the supported linked FreeRTOS scheduler ABIs."""
from ..common.registry import KernelMatch


def detect(image):
    # All anchors must have unique, defined symbols of the expected kind.
    def matches(name, kind):
        rows = image.symbols.get(name, set())
        if len(rows) != 1:
            return False
        address, size, actual = next(iter(rows))
        if not size or kind != actual:
            return False
        if kind == "STT_FUNC":
            return address & 1 and any(seg['p_flags'] & 1 and seg['p_vaddr'] <= (address & ~1)
                and (address & ~1) + size <= seg['p_vaddr'] + seg['p_filesz'] for seg in image.loads)
        return any(seg['p_flags'] & 2 and seg['p_vaddr'] <= address and
                   address + size <= seg['p_vaddr'] + seg['p_memsz'] for seg in image.loads)
    anchors = ("vTaskStartScheduler", "vTaskSuspendAll", "xTaskResumeAll", "pxCurrentTCB")
    if (all(matches(n, "STT_FUNC") for n in anchors[:-1]) and matches(anchors[-1], "STT_OBJECT")
            and not image.symbols.get("pxCurrentTCBs")):
        return KernelMatch("single-core", anchors)
    # Whole-program inlining and section GC can erase public scheduler
    # helpers. Require tick and dispatch plus a third scheduler routine,
    # and retain the single-core pointer, storage and Thumb checks.
    if matches("pxCurrentTCB", "STT_OBJECT") and not image.symbols.get("pxCurrentTCBs"):
        address, size, _ = next(iter(image.symbols["pxCurrentTCB"]))
        if (size == 4 and address % 4 == 0 and matches("xTaskIncrementTick", "STT_FUNC")
                and matches("vTaskSwitchContext", "STT_FUNC")):
            for name in ("vTaskStartScheduler", "xTaskResumeAll"):
                if matches(name, "STT_FUNC"):
                    return KernelMatch("single-core", (name, "xTaskIncrementTick", "vTaskSwitchContext", "pxCurrentTCB"))
    smp = (*anchors[:-1], "xTaskGetCurrentTaskHandleForCore", "pxCurrentTCBs")
    if (all(matches(n, "STT_FUNC") for n in smp[:-1]) and matches(smp[-1], "STT_OBJECT")
            and not image.symbols.get("pxCurrentTCB")):
        address, size, _ = next(iter(image.symbols[smp[-1]]))
        if address % 4 == 0 and size >= 8 and size % 4 == 0:
            return KernelMatch("smp", smp)
    return None
