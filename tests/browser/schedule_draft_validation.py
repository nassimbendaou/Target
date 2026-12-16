"""Check duplicate draft validation in the app with fully intercepted routes."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38175"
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
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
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
                json={"templates": [template], "inventories": [], "playbooks": []}
            )
        if path == "/api/jobs":
            return request.fulfill(json=[])
        if path == "/api/schedules":
            return request.fulfill(json={"schedules": [schedule]})
        if path.endswith("/preview"):
            if method == "POST":
                sent.append((method, path, request.request.post_data_json))
            return request.fulfill(
                json={"state": "enabled", "occurrences": ["2026-12-31T08:00:00Z"]}
            )
        if path.endswith("/journal"):
            return request.fulfill(json={"entries": []})
        if path == f"/api/schedules/{schedule['id']}" and method == "PUT":
            sent.append((method, path, request.request.post_data_json))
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
    page.get_by_role("button", name=f"Edit: {schedule['name']}").click()
    dialog = page.locator("#schedule-editor")
    alert = dialog.locator("#schedule-editor-error")
    preview = dialog.locator("#schedule-preview")
    save = dialog.locator("#schedule-save")

    def slot(index, item):
        return (
            dialog.locator(".schedule-slot").nth(index).locator(f'[data-slot="{item}"]')
        )

    def set_slot(index, ordinal, weekday):
        slot(index, "ordinal").select_option(str(ordinal))
        slot(index, "weekday").select_option(str(weekday))
        slot(index, "time").fill("09:00")

    dialog.get_by_role("button", name="Add monthly time").click()
    set_slot(1, 1, 2)
    if os.environ.get("TARGET_TEST_BASELINE"):
        with page.expect_response(
            lambda res: res.request.method == "POST" and res.url.endswith("/preview")
        ):
            preview.click()
        save.click()
        expect(alert).to_contain_text("Monthly time 2 duplicates")
        assert [x[0] for x in sent] == ["POST"], sent
        return page.close()
    for control in (preview, save):
        control.click()
        expect(alert).to_contain_text("Monthly time 2 duplicates")
        expect(slot(1, "time")).to_be_focused()
        assert sent == [], sent
    capture = os.environ.get("TARGET_TEST_SCREEN_DIR")
    if capture:
        page.screenshot(
            path=str(Path(capture) / f"target-schedule-validation-{width}.png")
        )

    # Two distinct ordinal rules can coincide on the same calendar date.
    set_slot(0, 4, 4)
    set_slot(1, -1, 4)
    expect(alert).not_to_be_visible()
    with page.expect_response(
        lambda res: res.request.method == "POST" and res.url.endswith("/preview")
    ):
        preview.click()
    expect(dialog.locator("#schedule-preview-status")).to_contain_text(
        "Draft projection"
    )
    save.click()
    expect(dialog).not_to_be_visible()
    assert [x[0] for x in sent] == ["POST", "PUT"], sent
    assert all(
        x[2]["rule"]["slots"]
        == [
            {"ordinal": 4, "weekday": 4, "time": "09:00"},
            {"ordinal": -1, "weekday": 4, "time": "09:00"},
        ]
        for x in sent
    ), sent
    assert not errors, errors
    assert not unexpected, unexpected
    page.close()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (390, 1440):
        run(browser, width)
    print("PASS: schedule draft validation in Chromium at 390px and 1440px.")
