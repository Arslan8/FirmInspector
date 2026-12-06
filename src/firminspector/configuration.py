"""Configuration facts supported by linked data extents or upstream API guards."""

ZEPHYR_EXPORTS = {
    "CONFIG_NUM_COOP_PRIORITIES", "CONFIG_NUM_PREEMPT_PRIORITIES", "CONFIG_NUM_METAIRQ_PRIORITIES",
    "CONFIG_SYS_CLOCK_TICKS_PER_SEC", "CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC", "CONFIG_MAIN_STACK_SIZE",
    "CONFIG_ISR_STACK_SIZE", "CONFIG_IDLE_STACK_SIZE", "CONFIG_SYSTEM_WORKQUEUE_STACK_SIZE",
    "CONFIG_SYSTEM_WORKQUEUE_PRIORITY", "CONFIG_MAX_THREAD_BYTES", "CONFIG_THREAD_MAX_NAME_LEN",
    "CONFIG_MP_MAX_NUM_CPUS", "CONFIG_HEAP_MEM_POOL_SIZE", "CONFIG_TIMESLICE_SIZE",
    "CONFIG_NUM_IRQS", "CONFIG_MAIN_THREAD_PRIORITY", "CONFIG_SMP", "CONFIG_MULTITHREADING",
    "CONFIG_THREAD_NAME", "CONFIG_THREAD_MONITOR", "CONFIG_TIMESLICING", "CONFIG_POLL",
    "CONFIG_TIMEOUT_64BIT", "CONFIG_USERSPACE", "CONFIG_TICKLESS_KERNEL",
}
SERVICE_CONFIG = {
    "configSUPPORT_DYNAMIC_ALLOCATION": ("xTaskCreate",),
    "configSUPPORT_STATIC_ALLOCATION": ("xTaskCreateStatic",),
    "configUSE_TIMERS": ("xTimerCreateTimerTask", "xTimerCreate", "prvTimerTask"),
    "configUSE_MUTEXES": ("xQueueCreateMutex", "xQueueCreateMutexStatic"),
    "configUSE_RECURSIVE_MUTEXES": ("xQueueGiveMutexRecursive", "xQueueTakeMutexRecursive"),
    "configUSE_COUNTING_SEMAPHORES": ("xQueueCreateCountingSemaphore", "xQueueCreateCountingSemaphoreStatic"),
    "configUSE_QUEUE_SETS": ("xQueueSelectFromSet", "xQueueAddToSet"),
}


def fact(value, kind, **details):
    return {"value": value, "evidence": {"kind": kind, **details}}


def _object(im, name):
    options = im.objects.get(name, [])
    if len({(o.addr,o.size) for o in options}) == 1:
        return options[0]
    return None


def infer(im, family, dwarf):
    result = {}
    if family == "Zephyr":
        for name in sorted(ZEPHYR_EXPORTS):
            vals = im.constants.get(name, set())
            if len(vals) == 1:
                value = next(iter(vals))
                if name.endswith("PRIORITY") and value >= 1 << (im.elf.elfclass-1):
                    value -= 1 << im.elf.elfclass
                result[name] = fact(value, "absolute_linker_symbol", symbol=name)
    if family != "FreeRTOS":
        return result
    for key, apis in SERVICE_CONFIG.items():
        found = [n for n in apis if n in im.names]
        if found:
            result[key] = fact(1, "upstream_conditional_api", functions=found,
                               sources=sorted({src for n in found for src in im.names[n]}))
    ready = _object(im, "pxReadyTasksLists")
    single = _object(im, "xDelayedTaskList1")
    if ready and single and ready.size % single.size == 0 and 1 <= ready.size // single.size <= 256:
        result["configMAX_PRIORITIES"] = fact(ready.size//single.size, "ready_list_array_extent",
                                             array_bytes=ready.size, list_bytes=single.size,
                                             sources=sorted({ready.source,single.source}))
    for src,key,scale in [("xTickCount","tick_width_bits",8), ("ucHeap","heap_storage_bytes",1)]:
        obj = _object(im, src)
        if obj and (key != "tick_width_bits" or obj.size in (2,4,8)):
            result[key]=fact(obj.size*scale, "allocated_object_extent", object=src, source=obj.source)
    if "task_name_bytes" in dwarf:
        result["configMAX_TASK_NAME_LEN"] = fact(dwarf["task_name_bytes"], "dwarf_array_bound",
                                                field="tskTaskControlBlock.pcTaskName")
    return result
