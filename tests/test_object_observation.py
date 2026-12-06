"""A bounded runtime workload uses observed handles, calling contexts and object generations."""
from firminspector.object_observation.trace import summarize


def entry(n, api, words, parent=None, actor=None, index=None):
    return dict(event="entry", call=n, api=api, words=words, pc=256, lr=0x109, parent=parent,
                actor=actor or dict(kind="task", tcb=101, name="worker", priority=1),
                notification_index=index)


def ret(n, value):
    return dict(event="return", call=n, r0=value)


def test_wrappers_and_handle_reuse_are_separate_lifetimes():
    trace = [
        entry(1, "xQueueCreateCountingSemaphore", [5, 1]),
        entry(2, "xQueueGenericCreate", [5, 0, 2], parent=1),
        entry(3, "xQueueGenericReset", [0x1200, 1], parent=2), ret(3, 1),
        ret(2, 0x1200), ret(1, 0x1200),
        entry(4, "xQueueSemaphoreTake", [0x1200, 0]), ret(4, 1),
        entry(5, "vQueueDelete", [0x1200]), ret(5, 123),
        entry(6, "xQueueReceive", [0x1200, 0, 0]), ret(6, 0),
        entry(7, "xQueueGenericCreate", [3, 4, 0]), ret(7, 0x1200),
        entry(8, "xQueueGenericSendFromISR", [0x1200, 22, 0, 0], actor={"kind":"exception", "number":22}),
        ret(8, 0),
        entry(9, "xQueueReceive", [0x1200, 0, 21]),
    ]
    result = summarize(trace, lambda e: None)
    first, second = result["objects"]
    assert (first["kind"], first["creation_calls"], first["lifetime_end"]) == ("counting", [2, 1], "delete_entered")
    assert (second["kind"], second["handle"]) == ("queue", first["handle"])
    edges = result["edges"]
    assert any(e["origin"] == "constructor_initialization" and e["object"] == first["id"] for e in edges)
    assert any(e["operation"] == "take" and e["object"] == first["id"] for e in edges)
    assert any(e["actor"]["kind"] == "exception" and e["object"] == second["id"]
               and e["outcomes"] == {"did_not_pass": 1} for e in edges)
    assert result["unresolved_object_arguments"] == result["unmatched_returns"] == 1


def test_notification_targets_and_suspended_calls_preserve_context():
    thread = dict(kind="task", tcb=55, name="main", priority=0)
    trace = [entry(1, "xTaskGenericNotifyWait", [2, 0, 0, 0, 15], actor=thread, index=2),
             entry(2, "vTaskGenericNotifyGiveFromISR", [55, 2], actor={"kind":"exception","number":15}, index=2),
             ret(2, 0), ret(1, 1),
             {"event":"task_delete", "call":3, "tcb":55, "actor":thread},
             entry(4, "ulTaskGenericNotifyTake", [2, 0, 0], actor=thread, index=2)]
    report = summarize(trace, lambda e: None)
    before, irq, after = report["notification_edges"]
    assert before["target_tcb"] == irq["target_tcb"] == after["target_tcb"] == 55
    assert before["target_generation"] == irq["target_generation"] == 1
    assert after["target_generation"] == 2
    assert before["index"] == irq["index"] == after["index"] == 2


def test_failed_and_pending_creators_never_manufacture_an_instance():
    result = summarize([entry(1, "xEventGroupCreate", []), ret(1, 0), entry(2, "xEventGroupCreate", [])],
                       lambda _: None)
    assert result["objects"] == []
    assert [x["outcome"] for x in result["creations"]] == ["allocation_failed", "return_unobserved"]
