"""Mocked desktop and mobile Chromium test for the template impact notice."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38178"
inventory = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
template = {
    "id": "demo",
    "kind": "custom",
    "version": 1,
    "name": "Local demo",
    "group": "Operations",
    "description": "Fixture",
    "available": True,
    "inventory": {"id": "local", "name": "Local"},
    "playbook_id": "smoke",
    "target_group": "control",
    "target_hosts": ["localhost"],
}
catalog = {
    "templates": [template],
    "inventories": [inventory, inventory | {"id": "second", "name": "Second fixture"}],
    "playbooks": [
        {"id": "smoke", "name": "Smoke"},
        {"id": "connectivity", "name": "Connectivity"},
    ],
    "template_targets": [
        {"inventory_id": "local", "groups": ["control", "development"]},
        {"inventory_id": "second", "groups": ["control"]},
    ],
}

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 950})
        errors, unknown, updates = [], [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def route(r):
            path = urlparse(r.request.url).path
            if r.request.url.startswith(origin + "/"):
                if path == "/api/templates/demo" and r.request.method == "PUT":
                    updates.append(r.request.post_data_json)
                    return r.fulfill(
                        status=409,
                        json={"error": "This template changed. Refresh and reopen it."},
                    )
                if r.request.method == "GET":
                    if path == "/api/auth/session":
                        return r.fulfill(
                            json={
                                "user": {"name": "Fixture", "roles": ["admin"]},
                                "csrf": "mock",
                                "can_manage_templates": True,
                            }
                        )
                    if path == "/api/catalog":
                        return r.fulfill(json=catalog)
                    if path == "/api/jobs":
                        return r.fulfill(json=[])
                    file = root / ("index.html" if path == "/" else path[1:])
                    if not file.is_file():
                        file = root / "public" / path[1:]
                    if file.is_file() and file.is_relative_to(root):
                        return r.fulfill(path=file)
            unknown.append(r.request.url)
            return r.abort()

        page.route("**/*", route)
        page.goto(origin + "/#templates")
        dialog = page.locator("#template-editor")
        impact = page.locator("#template-schedule-impact")
        name = dialog.locator('[name="name"]')
        playbook = dialog.locator('[name="playbook_id"]')
        inv = dialog.locator('[name="inventory_id"]')
        group = dialog.locator('[name="target_group"]')
        edit = page.get_by_role("button", name="Edit Local demo")
        edit.click()
        expect(impact).not_to_be_visible()
        name.fill("Renamed draft")
        expect(impact).not_to_be_visible()
        playbook.focus()
        page.keyboard.press("ArrowDown")
        expect(playbook).to_have_value("connectivity")
        expect(playbook).to_be_focused()
        expect(impact).to_contain_text("review and re-enable them")
        assert impact.evaluate(
            "(p) => p.parentElement.getAttribute('role') === 'status'"
        )
        assert dialog.evaluate("(el) => el.scrollWidth <= el.clientWidth")
        assert not updates
        destination = os.environ.get("TARGET_TEMPLATE_SCREENSHOTS")
        if destination:
            dialog.screenshot(
                path=str(Path(destination) / f"template-impact-{width}.png")
            )

        playbook.select_option("smoke")
        expect(impact).not_to_be_visible()
        group.select_option("development")
        expect(impact).to_be_visible()
        group.select_option("control")
        expect(impact).not_to_be_visible()
        inv.select_option("second")
        expect(group).to_have_value("control")
        expect(impact).to_be_visible()
        inv.select_option("local")
        group.select_option("control")
        expect(impact).not_to_be_visible()

        playbook.select_option("connectivity")
        archive = dialog.locator("#template-archive")
        archive.click()
        expect(impact).not_to_be_visible()
        dialog.locator("#template-keep").click()
        expect(archive).to_be_focused()
        expect(impact).to_be_visible()
        assert not updates
        dialog.locator("#template-save").click()
        expect(dialog.locator("#editor-error")).to_contain_text("Refresh and reopen")
        expect(impact).to_be_visible()
        expect(name).to_have_value("Renamed draft")
        assert len(updates) == 1 and updates[0]["version"] == 1
        assert set(updates[0]) == {
            "name",
            "group",
            "description",
            "playbook_id",
            "inventory_id",
            "target_group",
            "version",
        }
        dialog.locator("#editor-close").click()
        edit.click()
        expect(impact).not_to_be_visible()
        dialog.locator("#editor-close").click()

        page.locator("#template-new").click()
        playbook.select_option("connectivity")
        inv.select_option("local")
        group.select_option("development")
        expect(impact).not_to_be_visible()
        assert not errors, errors
        assert not unknown, unknown
        page.close()
    browser.close()
