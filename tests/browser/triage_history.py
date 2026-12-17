"""Mocked desktop/mobile Chromium regression for triage history availability."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38177"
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
failure = {
    "id": "11111111-2222-4333-8444-555555555555",
    "template": template,
    "status": "timed_out",
    "return_code": None,
    "events": [],
    "output": "",
}

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 950})
        errors, unknown = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        result = {"code": 503, "jobs": []}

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
        page.goto(origin + "/#triage")
        banner = page.locator("#triage-status")
        visible = page.locator("#triage-visible-count")
        count = page.locator("#triage-count")
        empty = page.locator("#triage-empty")
        refresh = page.locator("#triage-refresh")
        expect(banner).to_contain_text("Could not load history")
        print(width, "initial", count.inner_text(), visible.inner_text(), flush=True)
        expect(count).to_have_text("—", timeout=1000)
        expect(visible).to_have_text("History unavailable")
        expect(empty).not_to_be_visible()
        for stat in ("#triage-timed-out", "#triage-with-baseline"):
            expect(page.locator(stat)).to_have_text("—")

        def load(code, jobs):
            result.update(code=code, jobs=jobs)
            with page.expect_response(origin + "/api/jobs"):
                refresh.click()

        load(200, [])
        expect(count).to_have_text("0")
        expect(empty).to_be_visible()
        load(503, [])
        expect(banner).to_contain_text("last loaded history contained no failures")
        expect(visible).to_have_text("No failures in last loaded history")
        expect(count).to_have_text("—")
        expect(empty).not_to_be_visible()

        load(200, [failure])
        expect(count).to_have_text("1")
        load(503, [])
        expect(banner).to_contain_text("Showing the last loaded failures")
        expect(visible).to_have_text("1 of 1 failure in last loaded history")
        expect(count).to_have_text("—")
        expect(
            page.get_by_role("button", name="Inspect run: Local demo, run 11111111")
        ).to_be_enabled()
        destination = os.environ.get("TARGET_TRIAGE_SCREENSHOTS")
        if destination:
            page.screenshot(
                path=str(Path(destination) / f"triage-unavailable-{width}.png")
            )
        load(200, [failure])
        expect(count).to_have_text("1")
        expect(visible).to_have_text("1 of 1 failure")
        expect(banner).not_to_be_visible()

        # A healthy but empty snapshot loaded on Jobs is still a snapshot.
        result.update(code=200, jobs=[])
        with page.expect_response(origin + "/api/jobs"):
            page.goto(origin + "/?fresh#jobs", wait_until="load")
        expect(page.locator("#jobs-view")).to_be_visible()
        result["code"] = 503
        with page.expect_response(origin + "/api/jobs"):
            page.locator("#refresh-button").click()
        page.locator('[data-view="triage"]').click()
        expect(banner).to_contain_text("last loaded history contained no failures")
        expect(count).to_have_text("—")

        load(401, [])
        expect(page.locator("#signin-panel")).to_be_visible()
        expect(page.locator("#triage-view")).not_to_be_visible()
        assert not errors, errors
        assert not unknown, unknown
        page.close()
    browser.close()
