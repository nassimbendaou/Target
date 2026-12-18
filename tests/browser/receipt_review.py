"""Verify read-only receipt replay on existing Planning endpoints."""

import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(os.environ["TARGET_TEST_CHECKOUT"]).resolve() / "frontend"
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
    "name": "Schedule A",
    "template_id": "none",
    "rule": rule,
    "enabled": True,
}
with sync_playwright() as pw:
    chrome = os.environ.get("TARGET_TEST_CHROMIUM")
    browser = pw.chromium.launch(executable_path=chrome)
    page = browser.new_page(
        viewport={
            "width": int(os.environ.get("TARGET_TEST_WIDTH", "390")),
            "height": 960,
        }
    )
    state = dict(omit=False, unauth=False, preview_status=200, mode="missing")
    requests = []
    role = os.environ.get("TARGET_TEST_ROLE", "viewer")
    errors, unexpected = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
        path = urlparse(request.request.url).path
        if not request.request.url.startswith(origin + "/"):
            unexpected.append(request.request.url)
            return request.abort()
        if request.request.method != "GET":
            unexpected.append(request.request.method + " " + path)
            return request.abort()
        if path.startswith("/api/"):
            requests.append(path)
        if path == "/api/auth/session":
            return request.fulfill(
                json={"user": {"name": "Fixture", "roles": [role]}, "csrf": "mock"}
            )
        if path == "/api/catalog":
            return request.fulfill(
                json={"templates": [], "inventories": [inv], "playbooks": []}
            )
        if path == "/api/jobs":
            return request.fulfill(json=[])
        if path == "/api/schedules":
            return request.fulfill(json={"schedules": [schedule_a, schedule_b]})
        if path.endswith("/preview"):
            if state["preview_status"] != 200:
                return request.fulfill(status=state["preview_status"], json={})
            return request.fulfill(
                json={
                    "state": "enabled",
                    "occurrences": [preview_due],
                    "collisions": [],
                }
            )
        if path.endswith("/journal"):
            if state["unauth"]:
                return request.fulfill(
                    status=401, json={"error": "fixture unauthorized"}
                )
            is_first = f"/{a}/" in path
            first = {
                "scheduled_for": due,
                "recorded_at": due,
                "decision": "enqueued" if is_first else "maintenance_window",
                "job_id": "job-a" if is_first else None,
                "receipt": {"job_status": "succeeded", "snapshot_revision": "a" * 64}
                if is_first
                else None,
            }
            second = {
                "scheduled_for": preview_due,
                "recorded_at": preview_due,
                "decision": {
                    "linked_unknown": "enqueued",
                    "unlinked": "enqueued",
                    "invalid": "constructor",
                }.get(state["mode"], "worker_busy"),
                "job_id": "job-b" if state["mode"] == "linked_unknown" else None,
            }
            return request.fulfill(
                json={"entries": ([first] if state["omit"] else [first, second])}
            )
        path = root / ("index.html" if path == "/" else path[1:])
        if not path.is_file():
            path = root / "public" / path.relative_to(root)
        if path.is_file() and path.is_relative_to(root):
            return request.fulfill(path=path)
        unexpected.append(str(path))
        return request.abort()

    page.route("**/*", route)
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    page.clock.install(time=now)
    page.clock.pause_at(now.replace(second=1))
    page.goto(origin + "/#schedules")
    selector_a = page.locator("#receipt-compare-a")
    selector_b = page.locator("#receipt-compare-b")
    planning = page.locator("#planning-schedule")
    replay = page.get_by_role("button", name="Replay on Receipt B")
    path = page.locator("#receipt-comparison section").filter(
        has=page.get_by_role("heading", name="Review path")
    )

    def select_pair():
        selector_a.select_option(due)
        selector_b.select_option(preview_due)
        expect(replay).to_be_disabled()

    def mark_and_replay():
        count = len(requests)
        state_choice = path.get_by_role("checkbox", name="Linked run · current state")
        state_choice.check()
        expect(state_choice).to_have_accessible_description(
            "Mark the fields in the order you want to review them. · Step 1"
        )
        path.get_by_role("checkbox", name="Recorded decision").check()
        path.get_by_role(
            "checkbox", name="Captured input fingerprint · SHA-256"
        ).check()
        expect(path.locator("ol > li")).to_have_count(0)
        replay.focus()
        page.keyboard.press("Enter")
        lines = path.locator("ol > li")
        expect(lines).to_have_count(3)
        expect(lines.nth(0)).to_have_text("Linked run · current state: No run linked")
        expect(lines.nth(1)).to_have_text("Recorded decision: Skipped · Worker busy")
        expect(lines.nth(2)).to_have_text(
            "Captured input fingerprint · SHA-256: Captured fingerprint unavailable"
        )
        assert "Succeeded" not in path.inner_text()
        assert "a" * 64 not in path.inner_text()
        assert len(requests) == count, requests[count:]

    select_pair()
    mark_and_replay()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    screen = os.environ.get("TARGET_TEST_SCREEN")
    if screen:
        path.screenshot(path=screen)
    selector_a.select_option("")
    selector_b.select_option(due)
    selector_a.select_option(preview_due)
    expect(replay).to_be_disabled()
    selector_a.select_option("")
    selector_b.select_option("")
    select_pair()
    planning.select_option(b)
    expect(replay).to_have_count(0)
    expect(selector_a).to_have_value("")
    expect(selector_b).to_have_value("")
    select_pair()
    expect(path.get_by_role("checkbox")).to_have_count(1)
    planning.select_option(a)
    select_pair()
    mark_and_replay()
    state["omit"] = True
    page.get_by_role("button", name="Refresh planning").click()
    expect(replay).to_have_count(0)
    expect(selector_b).to_have_value("")
    state["omit"] = False
    page.get_by_role("button", name="Refresh planning").click()
    selector_b.select_option(preview_due)
    expect(replay).to_be_disabled()
    mark_and_replay()
    refresh = page.get_by_role("button", name="Refresh planning")
    for mode, choice, expected in [
        ("linked_unknown", "Linked run · current state", "State unavailable"),
        ("unlinked", "Linked run · current state", "Linked run unavailable"),
        ("invalid", "Recorded decision", "Decision unavailable"),
    ]:
        state["mode"] = mode
        with page.expect_response(lambda r: "/journal" in r.url):
            refresh.click()
        expect(replay).to_be_visible()
        if not path.get_by_role("checkbox", name=choice).is_checked():
            path.get_by_role("checkbox", name=choice).check()
        replay.click()
        expect(path.locator("ol > li").filter(has_text=expected)).to_have_count(1)
    # A peer-only projection refresh still goes through global 401 handling.
    state.update(mode="missing", preview_status=401)
    schedule_b["next_run_at"] = preview_due
    with page.expect_response(lambda r: "/preview" in r.url and r.status == 401):
        page.clock.fast_forward(10_001)
    expect(replay).to_have_count(0)
    expect(selector_a).to_have_value("")
    expect(selector_b).to_have_value("")
    state["preview_status"] = 200
    page.reload()
    select_pair()
    mark_and_replay()
    # A 503 from the other member of the parallel fetch must not mask a 401.
    state.update(unauth=True, preview_status=503)
    with page.expect_response(lambda r: "/journal" in r.url and r.status == 401):
        refresh.click()
    expect(replay).to_have_count(0)
    expect(selector_a).to_have_value("")
    expect(selector_b).to_have_value("")
    assert not errors, errors
    assert not unexpected, unexpected
    print("PASS: receipt replay, independent scope, refresh omission, 401, read-only.")
