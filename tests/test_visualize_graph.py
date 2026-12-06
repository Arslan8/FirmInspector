"""Optional browser checks. Install Playwright and run `playwright install --with-deps chromium`."""
import json
import re

import pytest

from firminspector.cli import main

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as driver:
        with driver.chromium.launch() as instance:
            yield instance


@pytest.fixture
def open_report(browser, tmp_path):
    errors = []
    with browser.new_context(offline=True) as context:
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        def check_request(request):
            if request.url.startswith(("https:", "http:")):
                errors.append(request.url)

        page.on("request", check_request)

        def open_html(report):
            source = tmp_path / "report.json"
            source.write_text(json.dumps(dict(schema_version=1, tool="FirmInspector", **report)))
            assert main(["visualize", str(source)]) == 0
            page.goto(source.with_suffix(".html").as_uri())
            return page

        yield open_html
    assert errors == []


def test_graph_keeps_shared_objects_and_notification_direction(open_report):
    actors = [dict(kind="task", name="worker", tcb=200, generation=i) for i in (1, 2)]
    sends = [dict(actor=actor, object=1, operation="send", role="object", entries=1) for actor in actors]
    notifications = [dict(actor=actors[src], target_tcb=200, target_generation=dst + 1,
                          operation="notify", origin="outermost_api", entries=1)
                     for src, dst in [(0, 1), (1, 0), (0, 0)]]
    page = open_report(dict(mode="observed_workload", status="completed_window", input_sha256="0" * 64,
                            objects=[dict(id=1, kind="queue", handle=400)], operations=[],
                            edges=sends, notification_edges=notifications))
    assert page.locator("#graph-view").is_visible()
    endpoints = page.locator(".graph-edge").evaluate_all(
        "edges => edges.map(e => [e.dataset.source, e.dataset.target])")
    assert sorted(map(tuple, endpoints)) == sorted([
        ("t-200-1", "o-1"), ("t-200-2", "o-1"), ("t-200-1", "t-200-2"),
        ("t-200-2", "t-200-1"), ("t-200-1", "t-200-1"),
    ])
    page.locator('.graph-node[data-node-id="o-1"]').press("Enter")
    page.get_by_role("button", name="Open in workload").click()
    assert page.locator("#workload-view").is_visible()
    assert "Queue #1" in page.locator("#inspector").inner_text()


def test_graph_lays_out_roles_and_keeps_both_roles_when_filtered(open_report):
    tasks = [dict(site=site, name=name) for site, name in enumerate(
        ["writer", "reader", "setup", "relay"], start=1)]
    relations = [
        dict(task_site=actor, object_site=20, operation=operation, operation_site=pc,
             object_resolution=resolution, evidence={})
        for pc, (actor, operation, resolution) in enumerate([
            (1, "send", "returned_handle"), (2, "peek", "returned_handle"),
            (2, "messages_waiting", "returned_handle"), (4, "send", "returned_handle"),
            (4, "receive", "mutable_handle_slot_candidate"),
        ], start=100)
    ]
    graph = dict(objects=[dict(site=20, kind="queue", family="queue")], relationships=relations,
                 creation_contexts=[dict(task_site=3, object_site=20, call_path=[])])
    page = open_report(dict(rtos={"family": "FreeRTOS"}, workload=dict(tasks=tasks, object_graph=graph)))

    def node(identifier):
        return page.locator(f'.graph-node[data-node-id="{identifier}"]')

    writer, reader, setup, queue = [node(i).bounding_box() for i in ("t-1", "t-2", "t-3", "o-20")]
    assert writer["x"] + writer["width"] < queue["x"]
    assert queue["x"] + queue["width"] < reader["x"]
    assert setup["y"] + setup["height"] < min(card["y"] for card in (writer, reader, queue))

    # Readers still perform the API call on the queue, even though their lane is on the right.
    assert page.locator('.graph-edge[data-source="t-2"][data-target="o-20"]').count() == 1
    relay = node("t-4")
    playwright.expect(relay).to_have_count(1)
    playwright.expect(relay).to_have_attribute("data-role", "mixed")
    page.locator("#graph-evidence").select_option("candidate")
    playwright.expect(relay).to_have_attribute("data-role", "mixed")
    playwright.expect(page.locator(".graph-edge")).to_have_count(1)


def test_graph_preserves_uncertainty_and_does_not_merge_missing_endpoints(open_report):
    name = 'sensor </script><i id="firmware-label">literal</i>'
    task = dict(name=name, site=2, entry=100)
    queue = dict(site=12, kind="queue", family="queue")
    uses = [dict(task_site=2, operation="receive", operation_site=pc, object_site=12,
                 object_resolution=why, evidence={})
            for pc, why in [(40, "returned_handle"), (42, "mutable_handle_slot_candidate")]]
    missing = [dict(task_site=2, operation="send", operation_site=pc, object_site=None,
                    object_resolution="unknown_handle", evidence={}) for pc in (50, 52)]
    page = open_report(dict(input={"sha256": "0" * 64}, rtos={"family": "FreeRTOS"},
                            workload=dict(tasks=[task], object_graph=dict(objects=[queue],
                                          operations=[], relationships=uses, unresolved=missing))))
    assert page.locator("#firmware-label").count() == 0
    mixed = page.locator('.graph-edge[data-category="mixed"]')
    assert mixed.get_attribute("data-record-count") == "2"
    mixed.press("Space")
    for evidence, pc in [("direct", "0x28"), ("candidate", "0x2a")]:
        page.locator("#graph-evidence").select_option(evidence)
        edge = page.locator(".graph-edge")
        assert edge.count() == 1
        assert edge.get_attribute("data-source") == "t-2"
        assert edge.get_attribute("data-target") == "o-12"
        record = page.locator("#graph-details .link-record")
        playwright.expect(record).to_have_count(1)
        playwright.expect(record).to_contain_text(re.compile(evidence, re.IGNORECASE))
        playwright.expect(record).to_contain_text(pc)
    page.locator("#graph-evidence").select_option("unresolved")
    targets = page.locator(".graph-edge").evaluate_all("edges => edges.map(e => e.dataset.target)")
    assert len(targets) == len(set(targets)) == 2


def test_one_report_explains_created_objects_and_partially_resolved_uses(open_report):
    task = dict(name="worker", entry=100, site=2)
    queue = dict(kind="queue", family="queue", api="queue_create", attributes=dict(length=10, item_size_bytes=4))
    graph = dict(objects=[dict(queue, site=10, handle_symbols=["localQueue"], caller="run_worker",
                               handle_checks=[dict(kind="null_check", site=44)]),
                          dict(queue, site=12, registry_names=["Commands"], caller="setup")],
                 creation_contexts=[dict(task_site=2, object_site=10, call_path=[])],
                 operations=[dict(site=80, operation="send", caller="send_command")],
                 unresolved=[dict(task_site=None, operation_site=80, object_site=12, operation="send",
                                  object_resolution="no_direct_task_path",
                                  evidence=dict(handle_resolution="mutable_handle_slot_candidate"))])
    startup = dict(status="blocked_main_call", scheduler="start_scheduler", site=88,
                   blocking_calls=[dict(caller="main", site=84, callee="halt")], loop_pc=400)
    page = open_report(dict(rtos={"family": "FreeRTOS"}, workload=dict(tasks=[task], object_graph=graph,
                                                                       scheduler_startup=startup)))
    details = page.locator("#graph-details")
    for phrase in ("localQueue", "Commands", "10 entries × 4 B", "Creation site in run_worker",
                   "Handle checked for null at 0x2c.", "No RTOS API use linked to this object after creation.",
                   "send (candidate)"):
        playwright.expect(details).to_contain_text(phrase)
    playwright.expect(page.locator("#notice")).to_contain_text("main cannot reach its call to start_scheduler")
    creation = page.locator('.graph-edge[data-source="t-2"][data-target="o-10"]')
    creation.press("Space")
    playwright.expect(details).to_contain_text("Creation call")
    use = page.locator('.graph-edge[data-target="o-12"]')
    use.press("Space")
    playwright.expect(details).to_contain_text("send_command · Task unresolved")
    playwright.expect(details).to_contain_text("Mutable handle slot candidate")
