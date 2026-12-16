"""Reproduce and verify a quiet schedules poll with two invented schedules."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38172"
a = "schedule-12345678-9abc-4def-abcd-123456789abc"
b = "schedule-02345678-9abc-4def-abcd-123456789abc"
due = "2026-12-16T08:00:00+00:00"
preview_due = "2026-12-17T08:00:00+00:00"
rule = {"frequency": "daily", "time": "09:00", "timezone": "Europe/Paris"}
inv = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
schedule_a = {
    "id": a,
    "name": "Schedule A",
    "template_id": "none",
    "rule": rule,
    "enabled": True,
}
schedule_b = {
    "id": b,
    "name": "Schedule B",
    "template_id": "none",
    "rule": rule,
    "enabled": True,
}
with sync_playwright() as pw:
    chrome = os.environ.get("TARGET_TEST_CHROMIUM")
    browser = pw.chromium.launch(executable_path=chrome)
    page = browser.new_page(viewport={"width": 390, "height": 900})
    state = {"journal_a": 0, "schedules": 0, "peer_changed": False}
    errors, unexpected = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
        path = urlparse(request.request.url).path
        if not request.request.url.startswith(origin + "/"):
            unexpected.append(request.request.url)
            return request.abort()
        if path == "/api/auth/session":
            return request.fulfill(
                json={"user": {"name": "Fixture", "roles": ["viewer"]}, "csrf": "mock"}
            )
        if path == "/api/catalog":
            return request.fulfill(
                json={"templates": [], "inventories": [inv], "playbooks": []}
            )
        if path == "/api/jobs":
            return request.fulfill(json=[])
        if path == "/api/schedules":
            state["schedules"] += 1
            return request.fulfill(json={"schedules": [schedule_a, schedule_b]})
        if path.endswith("/preview"):
            collisions = (
                [
                    {
                        "scheduled_for": preview_due,
                        "schedules": [
                            {"id": b, "name": "Schedule B", "timezone": "Europe/Paris"}
                        ],
                    }
                ]
                if state["peer_changed"]
                else []
            )
            return request.fulfill(
                json={
                    "state": "enabled",
                    "occurrences": [preview_due],
                    "collisions": collisions,
                }
            )
        if path.endswith("/journal"):
            if f"/{a}/" in path:
                state["journal_a"] += 1
            return request.fulfill(
                json={
                    "entries": [
                        {
                            "scheduled_for": due,
                            "recorded_at": due,
                            "decision": "worker_busy",
                            "job_id": None,
                        }
                    ]
                }
            )
        path = root / ("index.html" if path == "/" else path[1:])
        if not path.is_file():
            path = root / "public" / path.relative_to(root)
        if path.is_file() and path.is_relative_to(root):
            return request.fulfill(path=path)
        unexpected.append(str(path))
        return request.abort()

    page.route("**/*", route)
    page.clock.install()
    page.goto(origin + "/#schedules")
    summary = page.get_by_text("Occurrence receipt", exact=True)
    summary.click()
    field = page.get_by_role("searchbox", name="Search receipt evidence")
    field.fill("keep this unsent draft")
    expect(field).to_be_focused()
    count = state["journal_a"]
    schedule_b["next_run_at"] = preview_due
    state["peer_changed"] = True
    with page.expect_response(
        lambda response: response.url == origin + "/api/schedules"
    ):
        page.clock.fast_forward(10_001)
    expect(
        page.get_by_text("Same-time schedules · Shared worker risk", exact=True)
    ).to_be_visible(timeout=5000)
    expect(field).to_be_visible()
    expect(field).to_have_value("keep this unsent draft")
    expect(field).to_be_focused()
    assert state["journal_a"] == count, state

    # An explicit refresh on A still updates its journal.
    with page.expect_response(lambda response: f"/{a}/journal" in response.url):
        page.get_by_role("button", name="Refresh planning").click()
    expect(summary).to_be_visible()
    expect(field).not_to_be_visible()
    assert state["journal_a"] == count + 1, state
    summary.click()
    field.fill("A-only draft")

    # Selecting B renders its own receipt, without inheriting A's input.
    page.locator("#planning-schedule").select_option(b)
    expect(summary).to_be_visible()
    summary.click()
    expect(field).to_have_value("")
    assert not errors, errors
    assert not unexpected, unexpected
    print("PASS: peer projection refresh retains the active receipt and draft.")
