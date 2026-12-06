"""Check that the standalone reader preserves report identities, uncertainty and text."""
from html.parser import HTMLParser
import gzip
import json

import pytest

from firminspector.cli import main


class EmbeddedReport(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.active = False
        self.chunks = []
        self.ids = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()
        self.model = json.loads("".join(self.chunks))

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.ids.append(attributes.get("id"))
        if tag == "script":
            self.active = attributes.get("id") == "report-data"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.chunks.append(data)


def document(**fields):
    return dict(schema_version=1, tool="FirmInspector", tool_version="0.3.0", **fields)


def test_static_reader_keeps_task_identity_and_treats_names_as_text(tmp_path):
    label = 'Read&Write </script><b id="from-firmware"> μ'
    tasks = [dict(name=label, site=pc, entry=100) for pc in (2, 4)]
    obj = dict(site=12, kind="queue", family="queue", name=None, origin="creation_site",
               attributes={"length": 7, "item_size_bytes": 1})
    relations = [
        dict(task_site=t["site"], task_name=t["name"], task_entry=t["entry"], operation="send",
             operation_site=120, object_site=obj["site"], role="object", object_resolution=resolution,
             evidence={"call_path": []})
        for t, resolution in zip(tasks, ("returned_handle", "mutable_handle_slot_candidate"))
    ]
    graph = dict(objects=[obj], operations=[], relationships=relations, unresolved=[], coverage="partial_static")
    data = document(input={"sha256": "0"*64}, rtos={"family": "FreeRTOS"}, configuration={},
                    workload={"tasks": tasks, "object_graph": graph})
    report = tmp_path / "demo.json"
    report.write_text(json.dumps(data))
    assert main(["visualize", str(report)]) == 0
    page = EmbeddedReport(tmp_path / "demo.html")
    assert "from-firmware" not in page.ids
    assert [n["label"] for n in page.model["tasks"]] == [label, label]
    direct, candidate = sorted(page.model["links"], key=lambda edge: edge["category"], reverse=True)
    assert (direct["category"], candidate["category"]) == ("direct", "candidate")
    assert direct["object"] == candidate["object"] == page.model["objects"][0]["id"]
    assert direct["task"] != candidate["task"]


@pytest.mark.parametrize(("mode", "fields", "view"), [
    ("observed_workload", {"objects": [], "operations": [], "edges": []}, "observed"),
    ("dynamic_task_observation", {"startup_candidates": [], "observed_tasks": [], "unmatched_contexts": []}, "dispatch"),
])
def test_render_partial_empty_execution_reports(tmp_path, mode, fields, view):
    path = tmp_path / "limited.json"
    path.write_text(json.dumps(document(mode=mode, input_sha256="1"*64, machine="mps2-an385",
                                        status="partial_timeout", **fields)))
    out = tmp_path / "result.html"
    assert main(["visualize", str(path), "--output", str(out)]) == 0
    report = EmbeddedReport(out).model
    assert report["mode"] == view
    assert "partial" in report["status"].lower()
    assert not report["links"]


def test_reused_observed_handles_stay_separate_and_notify_targets_are_tasks(tmp_path):
    actor = dict(kind="task", name="worker", tcb=200, priority=1)
    instances = [dict(id=i, kind="queue", handle=400) for i in (1, 2)]
    edges = [dict(actor=dict(actor, generation=i), object=i, operation="send", role="object",
                  origin="outermost_api", entries=1, outcomes={"passed": 1}) for i in (1, 2)]
    notification = dict(actor=edges[0]["actor"], target_tcb=200, target_generation=2,
                        operation="notify", notification_index=0, origin="outermost_api", entries=1)
    path = tmp_path / "reuse.json"
    path.write_text(json.dumps(document(mode="observed_workload", status="completed_window",
                                        input_sha256="0"*64, objects=instances, edges=edges,
                                        operations=[], notification_edges=[notification])))
    assert main(["visualize", str(path)]) == 0
    model = EmbeddedReport(path.with_suffix(".html")).model
    sends = [edge for edge in model["links"] if edge["action"] == "send"]
    assert {edge["object"] for edge in sends} == {node["id"] for node in model["objects"]}
    assert len({edge["object"] for edge in sends}) == len({edge["task"] for edge in sends}) == 2
    notify, = [edge for edge in model["links"] if edge["action"] == "notify"]
    assert {notify["task"], notify["targetTask"]} == {edge["task"] for edge in sends}
    assert notify["object"] is None


@pytest.mark.parametrize("payload", ["[", '{"tool":"Other","schema_version":1}', '[]'])
def test_invalid_input_preserves_existing_output(tmp_path, payload):
    source, out = tmp_path / "input.json", tmp_path / "report.html"
    source.write_text(payload)
    out.write_text("existing report")
    with pytest.raises(SystemExit) as exc:
        main(["visualize", str(source), "-o", str(out)])
    assert exc.value.code == 2
    assert out.read_text() == "existing report"


def test_gzipped_report_and_source_path_protection(tmp_path):
    source = tmp_path / "dispatch.json.gz"
    data = document(mode="dynamic_task_observation", input_sha256="0"*64, status="unsupported",
                    detail="unrecognized port", startup_candidates=[], observed_tasks=[], unmatched_contexts=[])
    original = gzip.compress(json.dumps(data).encode())
    source.write_bytes(original)
    assert main(["visualize", str(source)]) == 0
    assert EmbeddedReport(tmp_path / "dispatch.html").model["mode"] == "dispatch"
    with pytest.raises(SystemExit) as exc:
        main(["visualize", str(source), "-o", str(source)])
    assert exc.value.code == 2
    assert source.read_bytes() == original
