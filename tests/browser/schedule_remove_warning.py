"""Check schedule deletion warning in the app with fully intercepted routes."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38176"
template = {
    "id": "local-check",
    "name": "Local check",
    "available": True,
    "inventory": {"id": "local", "name": "Local"},
    "target_group": "all",
    "target_hosts": ["localhost"],
}
schedule = {
    "id": "schedule-12345678-9abc-4def-abcd-123456789abc",
    "name": "Monthly operations checks",
    "template_id": template["id"],
    "version": 1,
    "enabled": True,
    "rule": {
        "frequency": "monthly_weekday",
        "timezone": "Europe/Paris",
        "slots": [{"ordinal": 1, "weekday": 2, "time": "09:00"}],
    },
}


def run(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(5000)
    sent, errors, unexpected = [], [], []
    deleted = paused = False
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
        nonlocal deleted, paused
        path = urlparse(request.request.url).path
        method = request.request.method
        if not request.request.url.startswith(origin + "/"):
            unexpected.append(request.request.url)
            return request.abort()
        if path == "/api/auth/session":
            return request.fulfill(
                json={
                    "user": {"name": "Fixture", "roles": ["admin"]},
                    "csrf": "mock",
                    "can_manage_schedules": True,
                }
            )
        if path == "/api/catalog":
            return request.fulfill(
                json={
                    "templates": [template],
                    "inventories": [
                        {
                            "id": "local",
                            "name": "Local",
                            "hosts": [],
                            "groups": {
                                "all": {"hosts": [], "children": [], "host_count": 0}
                            },
                        }
                    ],
                    "playbooks": [],
                }
            )
        if path == "/api/jobs":
            return request.fulfill(json=[])
        if path == "/api/schedules":
            return request.fulfill(
                json={
                    "schedules": []
                    if deleted
                    else [
                        schedule
                        | {"enabled": not paused, "version": 2 if paused else 1}
                    ]
                }
            )
        if path.endswith("/preview"):
            if method == "POST":
                sent.append((method, path, request.request.post_data_json))
            return request.fulfill(
                json={"state": "enabled", "occurrences": ["2026-12-31T08:00:00Z"]}
            )
        if path.endswith("/journal"):
            assert not deleted
            return request.fulfill(
                json={
                    "entries": [
                        {
                            "scheduled_for": "2026-12-15T08:00:00Z",
                            "recorded_at": "2026-12-15T08:00:00Z",
                            "decision": "maintenance_window",
                            "job_id": None,
                        }
                    ]
                }
            )
        if (
            path
            in {
                f"/api/schedules/{schedule['id']}/pause",
                f"/api/schedules/{schedule['id']}/remove",
            }
            and method == "POST"
        ):
            action = path.rsplit("/", 1)[-1]
            sent.append((action, request.request.post_data_json))
            paused = paused or action == "pause"
            deleted = action == "remove"
            return request.fulfill(json={"id": schedule["id"]})
        path = root / ("index.html" if path == "/" else path[1:])
        if not path.is_file():
            path = root / "public" / path.relative_to(root)
        if path.is_file() and path.is_relative_to(root):
            return request.fulfill(path=path)
        unexpected.append(str(path))
        return request.abort()

    page.route("**/*", route)
    page.goto(origin + "/#schedules")
    expect(
        page.locator("strong").get_by_text("Skipped · Maintenance window", exact=True)
    ).to_be_visible()
    edit = page.get_by_role("button", name=f"Edit: {schedule['name']}")
    dialog = page.locator("#schedule-editor")
    trigger = dialog.locator("#schedule-remove")
    keep = dialog.locator("#schedule-keep")
    remove = dialog.locator("#schedule-confirm-remove")
    edit.press("Enter")
    trigger.press("Enter")
    expect(keep).to_be_focused()
    if os.environ.get("TARGET_TEST_BASELINE"):
        expect(dialog.locator("#schedule-confirm")).to_contain_text("past runs")
        assert (
            "occurrence history" not in dialog.locator("#schedule-confirm").inner_text()
        )
        assert keep.get_attribute("aria-describedby") is None
        assert sent == []
        return page.close()
    description = (
        "Removing this schedule deletes its occurrence history, including skipped "
        "occurrences. Already queued jobs and past runs are kept. To stop future "
        "scheduling without losing the history, keep and pause this schedule instead."
    )
    expect(keep).to_have_accessible_description(description)
    expect(remove).to_have_accessible_description(description)
    assert sent == []
    capture = os.environ.get("TARGET_TEST_SCREEN_DIR")
    if capture:
        page.screenshot(path=str(Path(capture) / f"target-schedule-remove-{width}.png"))

    page.keyboard.press("Enter")
    expect(trigger).to_be_focused()
    assert sent == []
    dialog.locator("#schedule-cancel").press("Enter")
    page.get_by_role("button", name=f"Pause: {schedule['name']}").press("Enter")
    expect(
        page.get_by_role("button", name=f"Enable: {schedule['name']}")
    ).to_be_visible()
    expect(
        page.locator("strong").get_by_text("Skipped · Maintenance window", exact=True)
    ).to_be_visible()
    assert sent == [("pause", {"version": 1})], sent

    edit.press("Enter")
    trigger.press("Enter")
    expect(keep).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(remove).to_be_focused()
    page.keyboard.press("Enter")
    expect(dialog).not_to_be_visible()
    expect(page.locator("#schedule-notice")).to_contain_text(
        "Occurrence history removed"
    )
    expect(
        page.locator("strong").get_by_text("Skipped · Maintenance window", exact=True)
    ).not_to_be_visible()
    assert sent == [("pause", {"version": 1}), ("remove", {"version": 2})], sent
    assert not errors, errors
    assert not unexpected, unexpected
    page.close()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (390, 1440):
        run(browser, width)
    print("PASS: schedule removal warning in Chromium at 390px and 1440px.")
