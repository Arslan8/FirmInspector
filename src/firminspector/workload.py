"""Profile-linked RTOS task and synchronization API calls on Cortex-M.

Integers describe the initial API arguments at an independently discovered
machine instruction. A static site may execute zero, once or many times.
"""
from collections import Counter
from elftools.elf.elffile import ELFFile

from .freertos_creators import DYNAMIC_ABI, dynamic_creator
from .handle_symbols import annotate_handle_symbols
from .task_names import private_task_names
from .scheduler_startup import blocked_scheduler_call
from .thumb_sites import Image, find_calls
from .object_graph import CATALOGS, build_graph, empty_graph, stream_enum_entries
from .workload_apis import QUEUE_TYPES


# (argument word with entry, name, initial priority). Word 4 starts at [SP].
_TASKS = {
    "FreeRTOS": {"xTaskCreate": (0, 1, 4), "xTaskCreateStatic": (0, 1, 4),
                 "xTaskCreateAffinitySet": (0, 1, 4), "xTaskCreateStaticAffinitySet": (0, 1, 4)},
    "Zephyr": {name: (3, None, 7) for name in ("k_thread_create", "z_impl_k_thread_create")},
    "ChibiOS": {"chThdCreateStatic": (3, None, 2), "chThdCreateFromHeap": (4, 2, 3),
                "chThdCreateFromMemoryPool": (3, 1, 2),
                **{name: (None, None, None) for name in ("chThdCreate", "chThdCreateI",
                   "chThdCreateSuspended", "chThdCreateSuspendedI")}},
    "ThreadX": {name: (2, 1, 6) for name in ("tx_thread_create", "_tx_thread_create", "_txe_thread_create")},
    "RT-Thread": {"rt_thread_init": (2, 1, 6), "rt_thread_create": (1, 0, 4)},
    "RIOT": {"thread_create": (4, 6, 2)},
    "NuttX": {"task_create": (3, 0, 1), "kthread_create": (3, 0, 1),
              "pthread_create": (2, None, None)},
}
# Entries named 'queue-type' below are disambiguated by the actual FreeRTOS
# ucQueueType (queue.h), so ordinary data queues do not inflate semaphore counts.
_SYNC = {
    "FreeRTOS": {"xQueueGenericCreate": "queue-type", "xQueueGenericCreateStatic": "queue-type",
                 "xQueueCreateMutex": "mutex-type", "xQueueCreateMutexStatic": "mutex-type",
                 "xQueueCreateCountingSemaphore": "counting", "xQueueCreateCountingSemaphoreStatic": "counting"},
    "Zephyr": {"z_impl_k_sem_init": "limited", "k_sem_init": "limited",
               "z_impl_k_mutex_init": "mutex", "k_mutex_init": "mutex"},
    "ChibiOS": {"chSemObjectInit": "counting", "chBSemObjectInit": "binary", "chMtxObjectInit": "mutex"},
    "ThreadX": {**{n: "counting" for n in ("_txe_semaphore_create","_tx_semaphore_create","tx_semaphore_create")},
                **{n: "mutex" for n in ("_txe_mutex_create","_tx_mutex_create","tx_mutex_create")}},
    "RT-Thread": {"rt_sem_init": "counting", "rt_sem_create": "counting", "rt_mutex_init": "mutex", "rt_mutex_create": "mutex"},
    "RIOT": {"sema_create": "counting", "mutex_init": "mutex"},
    "NuttX": {"sem_init": "counting", "nxsem_init": "counting",
              "pthread_mutex_init": "mutex", "nxmutex_init": "mutex"},
}
_PRIORITY_CHANGE = {
    "FreeRTOS": {"vTaskPrioritySet": 1},
    "Zephyr": {"k_thread_priority_set": 1, "z_impl_k_thread_priority_set": 1},
    "ChibiOS": {"chThdSetPriority": 0},
    "ThreadX": {n: 1 for n in ("tx_thread_priority_change", "_tx_thread_priority_change", "_txe_thread_priority_change")},
}
_KERNEL_CREATORS = {"prvCreateIdleTasks", "xTimerCreateTimerTask", "vTaskStartScheduler", "prvCreateTimerTask",
                    "prvCheckForValidListAndQueue", "kernel_init", "chSysInit", "chInstanceObjectInit",
                    "z_init_static_threads", "z_setup_new_thread", "z_cstart"}


def _sync_row(api, model, words):
    if model == "queue-type":
        tag = words[4 if api.endswith("Static") else 2]
        kind = QUEUE_TYPES.get(tag, "unknown")
        return ("semaphores" if kind in ("counting", "binary", "mutex", "recursive_mutex")
                else "queues" if kind in ("queue", "queue_set") else "unclassified_queue_sites"), kind
    if model == "mutex-type":
        return "semaphores", {1: "mutex", 4: "recursive_mutex"}.get(words[0], "mutex_unspecified")
    if model == "limited":
        return "semaphores", "binary" if words[2] == 1 else "counting" if words[2] else "unknown"
    return "semaphores", model


def analyze_workload(elf_path, functions, rtos, *, use_dwarf=True):
    with open(elf_path, "rb") as stream:
        return analyze_stream(stream, functions, rtos, use_dwarf=use_dwarf)


def analyze_stream(stream, functions, rtos, *, use_dwarf=True, tick_bits=None, declared_tasks=(), declared_objects=()):
    tasks, sync = _TASKS.get(rtos, {}), _SYNC.get(rtos, {})
    mutations = _PRIORITY_CHANGE.get(rtos, {})
    catalog = CATALOGS.get(rtos)
    result = dict(priority_change_sites=[], tasks=[], semaphores=[], queues=[], unclassified_queue_sites=[],
                  object_graph=empty_graph("no_identified_object_api" if catalog else "unsupported_rtos"),
                  runtime_task_count=None, runtime_semaphore_count=None, observed_same_initial_priority=None,
                  task_site_count=None, semaphore_site_count=None, coverage="unsupported_rtos",
                  interpretation="Direct API sites in linked code. Reachability from reset, successful "
                                 "creation, runtime multiplicity, final priorities and object lifetimes are unproven.")
    if not (tasks or sync):
        return result
    image = Image(stream, functions)
    result["isa_evidence"] = image.isa_evidence
    if not image.supported:
        result["coverage"] = "unsupported_instruction_set"
        result["object_graph"] = empty_graph("unsupported_instruction_set")
        return result
    # C++ emits a local Itanium symbol for the ChibiOS inline binary
    # semaphore initializer when it is outlined. Its implementation delegates
    # to a counting semaphore. Classify outer user sites at their declared API.
    if rtos == "ChibiOS":
        for address, name in list(image.functions.items()):
            if name == "_ZL16chBSemObjectInitP19ch_binary_semaphoreb":
                image.functions[address] = "chBSemObjectInit"
    if rtos == "FreeRTOS":
        startup = blocked_scheduler_call(image, "vTaskStartScheduler")
        if startup:
            result["scheduler_startup"] = startup
        dynamic = dynamic_creator(image)
        if dynamic:
            image.functions[dynamic["entry"]] = DYNAMIC_ABI
            image.roots.add(dynamic["entry"])
            result["inferred_constructors"] = [dynamic]
            tasks = {**tasks, DYNAMIC_ABI: (0, 1, 4)}
    registration_apis = tasks.keys() | sync.keys() | mutations.keys()
    object_apis = catalog.CREATORS.keys() | catalog.OPERATIONS.keys() if catalog else set()
    names = registration_apis | object_apis
    apis = {pc: name for pc, name in image.functions.items() if name in names}
    result["identified_apis"] = sorted(registration_apis.intersection(apis.values()))
    if not apis and not declared_objects:
        result["coverage"] = "no_identified_creation_api"
        return result
    task_words = {pc: {n for n in tasks[api] if n is not None} for pc, api in apis.items() if api in tasks}
    task_entries = {pc: tasks[apis[pc]][0] for pc in task_words}
    requested = task_words.copy()
    if catalog:
        for pc, api in apis.items():
            creator = catalog.CREATORS.get(api)
            if creator:
                requested[pc] = set(range(creator.word_count))
            elif api in catalog.OPERATIONS:
                requested[pc] = set(catalog.OPERATIONS[api].parameter_args.values())
    calls = find_calls(image, apis, requested, task_entries)
    name_args = {pc: tasks[apis[pc]][1] for pc in task_words}
    private_names = private_task_names(ELFFile(stream), image, calls, name_args) if use_dwarf else {}
    for site, owner, dst, words, contexts, origin in calls:
        api = apis[dst]
        caller = image.functions.get(owner)
        # A public creating API implemented using another creating API is
        # represented at its outer user call site. Keep scheduler creation sites.
        if caller in tasks or caller in sync or caller in mutations:
            continue
        scope = ("kernel" if caller in _KERNEL_CREATORS else
                 "application" if caller and (caller == "main" or caller.startswith("main_")) else "unknown")
        row = dict(site=site, caller_pc=owner, caller=caller, api=api, target=dst, scope=scope)
        if origin:
            row["discovery_root"] = origin
        if api in mutations:
            value = words[mutations[api]]
            if rtos == "Zephyr" and value is not None and value >= 1 << 31:
                value -= 1 << 32
            result["priority_change_sites"].append(dict(row, new_priority=value))
        elif api in tasks:
            entry_arg, name_arg, priority_arg = tasks[api]
            raw = words[entry_arg] if entry_arg is not None else None
            entry = (raw & ~1) if raw is not None and raw & 1 and image.code(raw & ~1) else None
            priority = words[priority_arg] if priority_arg is not None else None
            if rtos == "Zephyr" and priority is not None and priority >= 1 << 31:
                priority -= 1 << 32
            row.update(entry=entry, entry_name=image.functions.get(entry),
                       name=image.string(words[name_arg]) if name_arg is not None else None,
                       priority=priority)
            if site in private_names:
                row["name"], row["name_evidence"] = private_names[site]
            if contexts:
                row["direct_caller_evidence"] = {field: contexts[i] for field, i in
                                                  zip(("entry", "name", "priority"), tasks[api]) if i in contexts}
            result["tasks"].append(row)
        elif api in sync:
            group, kind = _sync_row(api, sync[api], words)
            row["kind"] = kind
            result[group].append(row)
    priorities = [row["priority"] for row in result["tasks"]]
    result["known_initial_priority_site_counts"] = dict(sorted(Counter(p for p in priorities if p is not None).items()))
    result["unknown_initial_priority_sites"] = priorities.count(None)
    if len(priorities) >= 2 and all(p is not None for p in priorities):
        result["observed_same_initial_priority"] = len(set(priorities)) == 1
    result.update(task_site_count=len(result["tasks"]) if any(n in tasks for n in apis.values()) else None,
                  semaphore_site_count=len(result["semaphores"]) if any(n in sync for n in apis.values()) else None,
                  coverage="identified_direct_api_sites" if result["identified_apis"] else "no_identified_creation_api")
    if catalog and (object_apis.intersection(apis.values()) or declared_objects):
        candidates = {target: apis[target] for _, _, target, words, _, _ in calls
                      if apis[target] in ("xStreamBufferGenericCreate", "xStreamBufferGenericCreateStatic")
                      and words[2] == 2}
        enums = stream_enum_entries(ELFFile(stream), candidates) if use_dwarf and candidates else set()
        graph = build_graph(image, calls, [*result["tasks"], *declared_tasks], tasks, catalog,
                            tick_bits, enums, declared_objects)
        annotate_handle_symbols(ELFFile(stream), image, graph["objects"], graph["handle_stores"], use_dwarf=use_dwarf)
        result["object_graph"] = graph
    return result
