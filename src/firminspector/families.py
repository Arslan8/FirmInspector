"""Family-specific kernel implementations and boot messages with explicit evidence."""
import re

from .runtime_observation.port import find_restore_pair

RULES = {
    "FreeRTOS": (r"(?:vTaskSwitchContext|xTaskIncrementTick|vTaskStartScheduler|xTaskCreate(?:Static)?|vPortEnterCritical|vListInitialise|uxListRemove|pxCurrentTCB|pxReadyTasksLists|xDelayedTaskList1|xQueueGeneric(?:Create|Send)|prvInitialiseNewTask)",),
    "Zephyr": (r"(?:z_(?:cstart|ready_thread|reschedule|setup_new_thread|thread_entry|swap|main_thread|arm_pendsv|add_timeout|sys_post_kernel)|z_impl_k_(?:thread_create|sem_take|sem_give|mutex_lock|sleep|yield))",),
    "ChibiOS": (r"ch(?:Sys(?:Init|Unlock|Lock|Halt)|Sch(?:DoPreemption|RescheduleS|GoSleepS|WakeupS|ReadyI)|Thd(?:CreateStatic|CreateSuspended|CreateI|Sleep|Exit|Yield)|Sem(?:Wait|Signal)I?|MtxLock)",),
    "ThreadX": (r"_tx_(?:thread_(?:create|schedule|system_suspend|system_resume|initialize|execute_ptr|current_ptr)|initialize_(?:kernel_enter|high_level)|semaphore_(?:get|put|create)|byte_pool_create)",),
    "NuttX": (r"(?:nxsched_(?:add_readytorun|remove_readytorun|process_timer|resume|suspend|select_cpu)|nxsem_(?:post|wait|init|tickwait|trywait)|nx_(?:start|bringup)|nxtask_(?:create|activate)|g_readytorun)",),
    "RT-Thread": (r"rt_(?:thread_(?:startup|init|create|resume|suspend|self)|system_(?:scheduler_init|scheduler_start|timer_init)|schedule|object_(?:allocate|init)|sem_(?:take|release))",),
    "RTX5": (r"osRtx(?:Thread(?:Dispatch|ReadyPut|New|Switch|ListPut)|Info|KernelInitialize|Tick_Handler|SemaphoreNew)",),
    "RIOT": (r"(?:sched_run|sched_set_status|sched_context_switch_request|sched_active_thread|sched_threads|core_init|thread_yield_higher|thread_getpid|thread_create|kernel_init)",),
}

BANNERS = {
    "Zephyr": (rb"\*\*\* Booting (?:Zephyr OS|nRF Connect SDK) ", rb"Zephyr Kernel Version: "),
    "ChibiOS": (rb"ChibiOS/RT(?: Kernel)? [0-9]+\.[0-9]+",),
    "ThreadX": (rb"(?:Microsoft |Azure RTOS |Eclipse )?ThreadX [\w /()-]{0,64}Version [A-Za-z0-9]",),
    "FreeRTOS": (rb"FreeRTOS (?:Kernel )?[vV][0-9]+\.[0-9]+\.[0-9]+",),
    "NuttX": (rb"NuttShell \(NSH\) NuttX-",),
    "RIOT": (rb"main\(\): This is RIOT!", rb"RIOT OS kernel version: "),
    "RT-Thread": (rb"RT-Thread Operating System",),
}


def identify(im, matches=()):
    groups = {}
    for family, patterns in RULES.items():
        rule = re.compile("|".join(patterns))
        hits = [{"name": n, "sources": sorted(src)} for n, src in sorted(im.names.items()) if rule.fullmatch(n)]
        if family == "RIOT" and not any(h["name"].startswith("sched_") for h in hits):
            hits = []
        banners = []
        for pattern in BANNERS.get(family, ()):
            for addr, data in im.loaded:
                m = re.search(pattern, data)
                if m:
                    banners.append({"kind":"runtime_banner", "address":addr+m.start(), "text":m[0].decode("ascii")})
                    break
        sections = []
        if family == "Zephyr":
            for name in ("initlevel", "_static_thread_data_area", "device_area", "k_sem_area", "sw_isr_table"):
                if name in im.static_sections:
                    sections.append(name)
        ref_name = "FreeRTOS-Kernel" if family=="FreeRTOS" else family
        sdk = [m for m in matches if m.get("bundled_reference_families")==[ref_name]]
        if hits or banners or sections or sdk:
            groups[family] = dict(anchors=hits, banners=banners, iterable_sections=sections,
                                  sdk_function_count=len({m["address"] for m in sdk}))
        if (family == "FreeRTOS" and sdk and im.machine == "EM_ARM"
                and im.elf.elfclass == 32 and im.order == "little"):
            pair = find_restore_pair(im.loaded, im.exec_sections)
            if pair:
                groups[family]["paired_context_handlers"] = pair
    qualified = [name for name, g in groups.items()
                 if len(g["anchors"]) >= 2 or g["banners"] or g["sdk_function_count"] >= 3 or
                 g.get("paired_context_handlers") or
                 (name == "Zephyr" and "initlevel" in g["iterable_sections"] and len(g["iterable_sections"]) >= 3)]
    family = qualified[0] if len(qualified) == 1 else None
    return {"family": family, "status": "identified" if family else ("ambiguous" if qualified else "unknown"),
            "evidence": groups, "qualified_families": qualified}
