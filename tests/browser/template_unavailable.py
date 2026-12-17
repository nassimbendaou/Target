"""Role-aware unavailable-template guidance using intercepted Chromium requests."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38180"
inventory = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
blocked = {
    "id": "blocked-custom",
    "kind": "custom",
    "version": 1,
    "name": "Unavailable fixture",
    "group": "Operations",
    "description": "",
    "available": False,
    "inventory": {"id": "local", "name": "Local"},
    "playbook_id": "obsolete",
    "target_group": "control",
    "target_hosts": [],
}
ready = blocked | {
    "id": "ready-custom",
    "name": "Available fixture",
    "available": True,
    "playbook_id": "smoke",
    "target_hosts": ["localhost"],
}
catalog = {
    "templates": [blocked, ready],
    "inventories": [inventory],
    "playbooks": [{"id": "smoke", "name": "Smoke"}],
    "template_targets": [{"inventory_id": "local", "groups": ["control"]}],
}

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        for role in ("viewer", "operator", "admin"):
            page = browser.new_page(viewport={"width": width, "height": 950})
            errors, unexpected = [], []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def route(r):
                path = urlparse(r.request.url).path
                if r.request.url.startswith(origin + "/") and r.request.method == "GET":
                    if path == "/api/auth/session":
                        return r.fulfill(
                            json={
                                "user": {"name": "Fixture", "roles": [role]},
                                "csrf": "mock",
                                "can_manage_templates": role == "admin",
                                "can_operate": role != "viewer",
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
                unexpected.append((r.request.method, r.request.url))
                return r.abort()

            page.route("**/*", route)
            page.goto(origin + "/#templates")
            card = page.locator('[data-template-id="blocked-custom"]')
            expect(
                card.get_by_role("button", name="Run template: Unavailable fixture")
            ).to_be_disabled()
            edit = card.get_by_role("button", name="Edit Unavailable fixture")
            warning = card.locator(".template-unavailable")
            if role == "admin":
                expect(edit).to_be_visible()
                expect(warning).to_contain_text("Edit the template before running it.")
            else:
                expect(edit).to_have_count(0)
                expect(warning).to_contain_text("An administrator must review")
                expect(warning).not_to_contain_text("Edit the template")
            control = page.locator('[data-template-id="ready-custom"]')
            expect(control.locator(".template-unavailable")).to_have_count(0)
            live = control.get_by_role("button", name="Run template: Available fixture")
            if role == "viewer":
                expect(live).to_be_disabled()
            else:
                expect(live).to_be_enabled()
            if role == "operator" and (
                directory := os.environ.get("TARGET_ROLE_SCREENSHOTS")
            ):
                card.screenshot(
                    path=str(Path(directory) / f"template-unavailable-{width}.png")
                )
            assert not errors, errors
            assert not unexpected, unexpected
            page.close()
    browser.close()
