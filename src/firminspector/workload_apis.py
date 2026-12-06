"""FreeRTOS object ABI at linked Cortex-M functions (AAPCS, 16/32-bit ticks).

Word 0 is r0 and word 4 is the first stacked argument. Queue and semaphore
macros, and stream and message buffer macros, deliberately share functions.
Only describe common argument positions across supported upstream versions.
"""
from dataclasses import dataclass, field

from .linked.catalog import wait_operand


@dataclass(frozen=True)
class Creator:
    family: str
    kind: str
    storage_arg: int | None = None
    parameter_args: dict[str, int] = field(default_factory=dict)
    type_arg: int | None = None

    @property
    def word_count(self):
        fields = (*self.parameter_args.values(), self.storage_arg, self.type_arg)
        return max((idx for idx in fields if idx is not None), default=-1) + 1


@dataclass(frozen=True)
class Operation:
    family: str
    operation: str
    handle_args: tuple[int, ...] = (0,)
    roles: tuple[str, ...] = ("object",)
    parameter_args: dict[str, int] = field(default_factory=dict)
    from_isr: bool | None = False
    result: str | None = None

    @property
    def word_count(self):
        return max((*self.handle_args, *self.parameter_args.values()), default=-1) + 1


QUEUE_TYPES = {0: "queue", 1: "mutex", 2: "counting", 3: "binary", 4: "recursive_mutex", 5: "queue_set"}
_SEMAPHORES = {"binary", "counting", "mutex", "recursive_mutex", "mutex_unspecified"}
_MUTEX_TYPES = {1: "mutex", 4: "recursive_mutex"}
_QUEUE_ARGS = {"length": 0, "item_size_bytes": 1}
_BUFFER_ARGS = {"capacity_bytes": 0, "trigger_bytes": 1}
_COUNT_ARGS = {"maximum_count": 0, "initial_count": 1}
_TIMER_ARGS = {"name_address": 0, "period_ticks": 1, "auto_reload": 2, "timer_id": 3, "callback": 4}

# The two arguments added for stream-buffer completion callbacks in newer
# releases follow the original object arguments; neither is assumed present.
CREATORS = {
    "xQueueGenericCreate": Creator("queue", "unknown", parameter_args=_QUEUE_ARGS, type_arg=2),
    "xQueueGenericCreateStatic": Creator("queue", "unknown", 3, _QUEUE_ARGS, 4),
    "xQueueCreateMutex": Creator("queue", "mutex_unspecified", type_arg=0),
    "xQueueCreateMutexStatic": Creator("queue", "mutex_unspecified", 1, type_arg=0),
    "xQueueCreateCountingSemaphore": Creator("queue", "counting", parameter_args=_COUNT_ARGS),
    "xQueueCreateCountingSemaphoreStatic": Creator("queue", "counting", 2, _COUNT_ARGS),
    "xQueueCreateSet": Creator("queue", "queue_set", parameter_args={"length": 0}),
    "xQueueCreateSetStatic": Creator("queue", "queue_set", 2, {"length": 0}),
    "xStreamBufferGenericCreate": Creator("stream_buffer", "unknown", parameter_args=_BUFFER_ARGS, type_arg=2),
    "xStreamBufferGenericCreateStatic": Creator("stream_buffer", "unknown", 4, _BUFFER_ARGS, 2),
    "xEventGroupCreate": Creator("event_group", "event_group"),
    "xEventGroupCreateStatic": Creator("event_group", "event_group", 0),
    "xTimerCreate": Creator("timer", "timer", parameter_args=_TIMER_ARGS),
    "xTimerCreateStatic": Creator("timer", "timer", 5, _TIMER_ARGS),
}


def _word(words, idx):
    if idx is not None and idx < len(words) and isinstance(words[idx], int):
        return words[idx]
    return None


def _attributes(words, fields):
    return {name: value for name, idx in fields.items() if (value := _word(words, idx)) is not None}


def describe_creation(api, words, *, stream_type_enum=False):
    spec = CREATORS[api]
    tag = _word(words, spec.type_arg)
    kind = spec.kind
    if spec.family == "queue" and spec.type_arg is not None:
        kind = (_MUTEX_TYPES if spec.kind == "mutex_unspecified" else QUEUE_TYPES).get(tag, kind)
    elif spec.family == "stream_buffer":
        # Older xIsMessageBuffer was a boolean, while xStreamBufferType is
        # an enum. Only a verified enum ABI can identify a batching buffer.
        if tag == 0:
            kind = "stream_buffer"
        elif tag == 1:
            kind = "message_buffer"
        elif tag == 2 and stream_type_enum:
            kind = "batching_stream_buffer"
    return kind, _attributes(words, spec.parameter_args)


OPERATIONS = {}


def _operations(family, names, action, *, handles=(0,), roles=("object",), result=None, **params):
    for name in names.split():
        fields = params.copy()
        wait = wait_operand("freertos", name)
        if wait is not None:
            fields.setdefault("wait_ticks", wait)
        OPERATIONS[name] = Operation(family, action, handles, roles, fields, name.endswith("FromISR"), result)


_operations("queue", "xQueueGenericSend", "send", result="pass", copy_position=3)
_operations("queue", "xQueueGenericSendFromISR", "send", result="pass", copy_position=3)
_operations("queue", "xQueueReceive", "receive", result="pass", wait_ticks=2)
_operations("queue", "xQueueReceiveFromISR", "receive", result="pass")
_operations("queue", "vQueueWaitForMessageRestricted", "wait_for_message", wait_ticks=1)
_operations("queue", "xQueuePeek", "peek", result="pass", wait_ticks=2)
_operations("queue", "xQueuePeekFromISR", "peek", result="pass")
_operations("queue", "xQueueTakeMutexRecursive xQueueSemaphoreTake", "take", result="pass", wait_ticks=1)
_operations("queue", "xQueueGiveMutexRecursive xQueueGiveFromISR", "give", result="pass")
_operations("queue", "xQueueAddToSet", "add_to_set", handles=(0, 1), roles=("member", "set"), result="pass")
_operations("queue", "xQueueRemoveFromSet", "remove_from_set", handles=(0, 1), roles=("member", "set"), result="pass")
_operations("queue", "xQueueSelectFromSet", "select", roles=("set",), result="handle", wait_ticks=1)
_operations("queue", "xQueueSelectFromSetFromISR", "select", roles=("set",), result="handle")
_operations("queue", "vQueueAddToRegistry", "register_name", name_address=1)
_operations("queue", "vQueueUnregisterQueue", "unregister")
_operations("queue", "xQueueGenericReset", "reset", result="pass", new_queue=1)
_operations("queue", "vQueueDelete", "delete")
_operations("queue", "uxQueueMessagesWaiting uxQueueMessagesWaitingFromISR", "messages_waiting")
_operations("queue", "uxQueueSpacesAvailable", "spaces_available")
_operations("queue", "xQueueGetMutexHolder xQueueGetMutexHolderFromISR", "get_mutex_holder")
_operations("queue", "xQueueIsQueueFullFromISR", "is_full")
_operations("queue", "xQueueIsQueueEmptyFromISR", "is_empty")
_operations("queue", "xQueueGenericGetStaticBuffers", "get_storage", result="pass")
_operations("queue", "pcQueueGetName", "get_name")
_operations("queue", "uxQueueGetQueueLength", "get_length")
_operations("queue", "uxQueueGetQueueItemSize", "get_item_size")

_operations("stream_buffer", "xStreamBufferSend xStreamBufferSendFromISR", "send", result="bytes", requested_bytes=2)
_operations("stream_buffer", "xStreamBufferReceive xStreamBufferReceiveFromISR", "receive", result="bytes", requested_bytes=2)
_operations("stream_buffer", "vStreamBufferDelete", "delete")
_operations("stream_buffer", "xStreamBufferReset xStreamBufferResetFromISR", "reset", result="pass")
_operations("stream_buffer", "xStreamBufferSetTriggerLevel", "set_trigger_level", result="pass", trigger_bytes=1)
_operations("stream_buffer", "xStreamBufferIsFull", "is_full")
_operations("stream_buffer", "xStreamBufferIsEmpty", "is_empty")
_operations("stream_buffer", "xStreamBufferBytesAvailable", "bytes_available")
_operations("stream_buffer", "xStreamBufferSpacesAvailable", "spaces_available")
_operations("stream_buffer", "xStreamBufferNextMessageLengthBytes", "next_message_length")
_operations("stream_buffer", "xStreamBufferSendCompletedFromISR", "send_completed", result="pass")
_operations("stream_buffer", "xStreamBufferReceiveCompletedFromISR", "receive_completed", result="pass")
_operations("stream_buffer", "xStreamBufferGetStaticBuffers", "get_storage", result="pass")
_operations("stream_buffer", "uxStreamBufferGetStreamBufferNotificationIndex", "get_notification_index")
_operations("stream_buffer", "vStreamBufferSetStreamBufferNotificationIndex", "set_notification_index", index=1)

_operations("event_group", "xEventGroupWaitBits", "wait", bits=1, clear_on_exit=2, wait_for_all=3)
_operations("event_group", "xEventGroupSetBits", "set_bits", bits=1)
_operations("event_group", "xEventGroupClearBits", "clear_bits", bits=1)
_operations("event_group", "xEventGroupSetBitsFromISR", "request_set_bits", bits=1, result="pass")
_operations("event_group", "xEventGroupClearBitsFromISR", "request_clear_bits", bits=1, result="pass")
_operations("event_group", "xEventGroupGetBitsFromISR", "get_bits")
_operations("event_group", "xEventGroupSync", "sync", set_bits=1, wait_bits=2)
_operations("event_group", "xEventGroupGetStaticBuffer", "get_storage", result="pass")
_operations("event_group", "vEventGroupDelete", "delete")

# A timer command sends a request to the daemon. Successful enqueue does not
# prove it has processed the command, including a request to delete the timer.
_operations("timer", "xTimerGenericCommandFromTask xTimerGenericCommandFromISR",
            "request_command", command_id=1, optional_ticks=2, result="pass")
OPERATIONS["xTimerGenericCommand"] = Operation("timer", "request_command",
        parameter_args={"command_id": 1, "optional_ticks": 2}, from_isr=None, result="pass")
_TIMER_COMMANDS = {0: "start", 1: "start", 2: "reset", 3: "stop", 4: "change_period", 5: "delete",
                  6: "start", 7: "reset", 8: "stop", 9: "change_period"}
_operations("timer", "xTimerIsTimerActive", "is_active")
_operations("timer", "pvTimerGetTimerID", "get_id")
_operations("timer", "vTimerSetTimerID", "set_id", timer_id=1)
_operations("timer", "xTimerGetReloadMode uxTimerGetReloadMode", "get_reload_mode")
_operations("timer", "vTimerSetReloadMode", "set_reload_mode", auto_reload=1)
_operations("timer", "xTimerGetExpiryTime", "get_expiry")
_operations("timer", "xTimerGetPeriod", "get_period")
_operations("timer", "pcTimerGetName", "get_name")
_operations("timer", "xTimerGetStaticBuffer", "get_storage", result="pass")

# GenericNotify gained an index argument in V10.4. Its target word stayed
# fixed. Do not decode the shifting value/action positions from its name.
_operations("task_notification", "xTaskGenericNotify xTaskGenericNotifyFromISR", "notify", roles=("task",), result="pass")
_operations("task_notification", "vTaskGenericNotifyGiveFromISR", "notify_give", roles=("task",), index=1)
_operations("task_notification", "vTaskNotifyGiveFromISR", "notify_give", roles=("task",))
_operations("task_notification", "xTaskGenericNotifyWait", "notify_wait", handles=(), roles=(), index=0)
_operations("task_notification", "xTaskNotifyWait", "notify_wait", handles=(), roles=(), wait_ticks=3)
_operations("task_notification", "ulTaskGenericNotifyTake", "notify_take", handles=(), roles=(), index=0)
_operations("task_notification", "ulTaskNotifyTake", "notify_take", handles=(), roles=(), wait_ticks=1)
_operations("task_notification", "xTaskGenericNotifyStateClear ulTaskGenericNotifyValueClear",
            "notify_clear", roles=("task",), index=1)
_operations("task_notification", "xTaskNotifyStateClear ulTaskNotifyValueClear", "notify_clear", roles=("task",))


def describe_operation(api, words, kind=None):
    spec = OPERATIONS[api]
    attributes = _attributes(words, spec.parameter_args)
    action = spec.operation
    if spec.family == "queue":
        if action == "send" and kind in _SEMAPHORES:
            action = "give"
        elif action == "receive" and kind in _SEMAPHORES:
            action = "take"
        elif action == "send" and attributes.get("copy_position") == 2:
            action = "overwrite"
    elif api == "xEventGroupClearBits" and attributes.get("bits") == 0:
        # xEventGroupGetBits is the zero-mask form of this call.
        action = "get_bits"
    elif spec.family == "timer" and action == "request_command":
        command = _TIMER_COMMANDS.get(attributes.get("command_id"))
        if command:
            action = "request_" + command
    return action, attributes
