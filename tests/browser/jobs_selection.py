"""Mocked Chromium regression for an explicitly selected run leaving history."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38181"
template = {
    "id": "demo",
    "name": "Local demo",
    "group": "Control",
    "available": True,
    "inventory": {"id": "local", "name": "Local"},
    "target_group": "all",
    "target_hosts": ["localhost"],
}
inventory = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
a = {
    "id": "11111111-2222-4333-8444-555555555555",
    "template": template | {"name": "Run A"},
    "status": "timed_out",
    "return_code": None,
    "events": [],
    "output": "Only A",
}
b = a | {
    "id": "22222222-2222-4333-8444-555555555555",
    "template": template | {"name": "Run B"},
    "status": "succeeded",
    "output": "Only B",
}

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 950})
        errors, unknown = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        result = {"code": 200, "jobs": [b, a]}

        def route(r):
            path = urlparse(r.request.url).path
            if r.request.url.startswith(origin + "/") and r.request.method == "GET":
                if path == "/api/auth/session":
                    return r.fulfill(
                        json={
                            "user": {"name": "Fixture", "roles": ["viewer"]},
                            "csrf": "mock",
                        }
                    )
                if path == "/api/catalog":
                    return r.fulfill(
                        json={
                            "templates": [template],
                            "inventories": [inventory],
                            "playbooks": [],
                        }
                    )
                if path == "/api/jobs":
                    return r.fulfill(status=result["code"], json=result["jobs"])
                file = root / ("index.html" if path == "/" else path[1:])
                if not file.is_file():
                    file = root / "public" / path[1:]
                if file.is_file() and file.is_relative_to(root):
                    return r.fulfill(path=file)
            unknown.append(r.request.url)
            return r.abort()

        page.route("**/*", route)
        page.goto(origin + "/#jobs")
        name = page.locator("#detail-name")
        detail = page.locator("#detail-content")
        empty = page.locator("#detail-empty")
        refresh = page.locator("#refresh-button")
        compare = page.locator("#compare-selected")
        cancel = page.locator("#cancel-button")
        open_b = page.get_by_role("button", name=f"Inspect Run B run {b['id']}")
        open_a = page.get_by_role("button", name=f"Inspect Run A run {a['id']}")
        expect(name).to_have_text("Run B")

        def load(code, jobs, button=None):
            result.update(code=code, jobs=jobs)
            with page.expect_response(origin + "/api/jobs"):
                (button or refresh).click()

        def missing():
            expect(empty).to_contain_text("no longer in recent history", timeout=1400)
            expect(detail).not_to_be_visible()
            expect(compare).not_to_be_visible()
            expect(cancel).not_to_be_visible()
            expect(page.locator("#jobs-body tr.selected")).to_have_count(0)

        open_a.click()
        expect(name).to_have_text("Run A")
        load(200, [b])
        missing()
        expect(open_b).to_be_enabled()
        expect(refresh).to_be_focused()
        load(503, [])
        missing()
        expect(page.locator("#history-notice")).to_contain_text("Could not load jobs")
        load(200, [])
        missing()
        load(200, [b, a])
        missing()
        destination = os.environ.get("TARGET_SELECTION_SCREENSHOTS")
        if destination:
            empty.locator("..").screenshot(
                path=str(Path(destination) / f"selection-missing-{width}.png")
            )
        open_b.click()
        expect(name).to_have_text("Run B")

        page.locator('[data-view="triage"]').click()
        page.get_by_role("button", name="View output: Run A, run 11111111").click()
        expect(name).to_have_text("Run A")
        load(200, [b])
        missing()
        load(200, [b, a])
        missing()

        page.locator('[data-view="compare"]').click()
        page.locator("#baseline-run").select_option(a["id"])
        page.locator("#inspect-baseline").click()
        expect(name).to_have_text("Run A")
        load(200, [b])
        missing()
        load(401, [])
        expect(page.locator("#signin-panel")).to_be_visible()
        expect(page.locator("#jobs-view")).not_to_be_visible()

        result.update(code=200, jobs=[b, a])
        page.goto(origin + "/?fresh#jobs")
        expect(name).to_have_text("Run B")
        load(200, [a])
        expect(name).to_have_text("Run A")
        assert not errors, errors
        assert not unknown, unknown
        page.close()
    browser.close()
