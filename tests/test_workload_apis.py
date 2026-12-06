"""Public FreeRTOS ABI distinctions observed in V10.0.1 and V11.3.3."""
from firminspector.workload_apis import CREATORS, OPERATIONS, describe_creation, describe_operation


def test_shared_creation_entries_use_the_actual_discriminator():
    api = "xQueueGenericCreateStatic"
    words = [5, 8, 0x20008000, 0x20008100, 0]
    assert CREATORS[api].storage_arg == 3
    assert describe_creation(api, words) == ("queue", {"length": 5, "item_size_bytes": 8})
    assert describe_creation(api, [1, 0, 0, words[3], 3])[0] == "binary"
    assert describe_creation(api, words[:4])[0] == "unknown"
    assert describe_creation("xQueueCreateMutex", [4])[0] == "recursive_mutex"
    assert describe_creation("xQueueCreateCountingSemaphore", [7, 0]) == (
        "counting", {"maximum_count": 7, "initial_count": 0})
    assert describe_creation("xQueueCreateSet", [4]) == ("queue_set", {"length": 4})


def test_message_stream_and_batching_share_only_verified_words():
    api = "xStreamBufferGenericCreateStatic"
    assert CREATORS[api].storage_arg == 4
    assert CREATORS[api].word_count == 5
    for tag, kind in ((0, "stream_buffer"), (1, "message_buffer"), (2, "unknown")):
        words = [128, 7, tag, 0x20003000, 0x20004000]
        assert describe_creation(api, words) == (kind, {"capacity_bytes": 128, "trigger_bytes": 7})
        assert describe_creation(api, words + [0x1001, 0x2001]) == describe_creation(api, words)
    assert describe_creation(api, [128, 7, 2], stream_type_enum=True)[0] == "batching_stream_buffer"


def test_physical_entry_can_have_different_operation_meanings():
    send = "xQueueGenericSend"
    assert describe_operation(send, [0x200, 0, 3, 0], "binary")[0] == "give"
    assert describe_operation(send, [0x200, 0, 3, 0], "queue")[0] == "send"
    assert describe_operation(send, [0x200, 0, 3, 2], "queue")[0] == "overwrite"
    assert describe_operation("xEventGroupClearBits", [0x300, 0])[0] == "get_bits"
    assert describe_operation("xEventGroupClearBits", [0x300, 2])[0] == "clear_bits"
    assert describe_operation("xTimerGenericCommandFromTask", [0x400, 5])[0] == "request_delete"
    assert OPERATIONS["xTimerGenericCommand"].from_isr is None


def test_handle_roles_and_widths():
    member = OPERATIONS["xQueueAddToSet"]
    assert list(zip(member.roles, member.handle_args)) == [("member", 0), ("set", 1)]
    assert OPERATIONS["xTaskGenericNotify"].handle_args == (0,)
    assert OPERATIONS["xTaskGenericNotifyWait"].handle_args == ()
    assert describe_operation("xTaskGenericNotify", [0x200, 5, 2, 1]) == ("notify", {})
    assert "wait_ticks" not in describe_operation("xStreamBufferReceiveFromISR", [0x200, 0x300, 32, 0x400])[1]
    assert OPERATIONS["xStreamBufferReceiveFromISR"].result == "bytes"
    for spec in OPERATIONS.values():
        assert len(spec.roles) == len(spec.handle_args)
        assert all(idx < spec.word_count for idx in (*spec.handle_args, *spec.parameter_args.values()))
