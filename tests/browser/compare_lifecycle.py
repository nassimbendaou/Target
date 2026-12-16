"""Mocked Chromium check for the recorded lifecycle panel in Compare."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38176"
due = "2026-12-16T08:00:00+00:00"
tpl = {
    "id": "demo",
    "name": "Local connectivity",
    "available": True,
    "group": "Control",
    "inventory": {"id": "local", "name": "Local"},
    "target_group": "all",
    "target_hosts": ["localhost"],
}
inv = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}


def run(run_id, events):
    return {
        "id": run_id,
        "template": tpl,
        "status": "cancelled",
        "created_at": due,
        "finished_at": due,
        "return_code": None,
        "output": "Example output",  # No useful difference in the raw text.
        "events": [
            {"id": number, "event": event, "occurred_at": due}
            for number, event in events
        ],
    }


early = run("12345678-9abc-4def-abcd-123456789abc", [(1, "queued"), (4, "cancelled")])
late = run(
    "99999999-9abc-4def-abcd-123456789abc",
    [(2, "queued"), (8, "started"), (9, "cancellation_requested"), (10, "cancelled")],
)

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 950})
        errors, unknown = [], []
        signed_out = False
        jobs_code = 200
        history = [late, early]
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def route(r):
            global signed_out
            path = urlparse(r.request.url).path
            if not r.request.url.startswith(origin + "/"):
                unknown.append(r.request.url)
                return r.abort()
            if path == "/api/auth/session":
                if signed_out:
                    return r.fulfill(status=401, json={})
                return r.fulfill(
                    json={
                        "user": {"name": "Fixture", "roles": ["viewer"]},
                        "csrf": "mock",
                    }
                )
            if path == "/api/auth/logout" and r.request.method == "POST":
                signed_out = True
                return r.fulfill(json={})
            if path == "/api/catalog":
                return r.fulfill(
                    json={"templates": [tpl], "inventories": [inv], "playbooks": []}
                )
            if path == "/api/jobs":
                return r.fulfill(
                    status=jobs_code, json=history if jobs_code == 200 else {}
                )
            file = root / ("index.html" if path == "/" else path[1:])
            if not file.is_file():
                file = root / "public" / path[1:]
            if file.is_file() and file.is_relative_to(root):
                return r.fulfill(path=file)
            unknown.append(path)
            return r.abort()

        page.route("**/*", route)
        page.goto(origin + "/#compare")
        status = page.locator("#compare-lifecycle-status")
        left = page.locator("#baseline-lifecycle-event")
        right = page.locator("#candidate-lifecycle-event")
        expect(status).to_have_text("First differing recorded event · Step 2")
        expect(left).to_have_text("Run cancelled · Event #4")
        expect(right).to_have_text("Execution started · Event #8")
        expect(page.locator("#output-state-compare")).to_have_text("Identical")
        region = page.get_by_role("region", name="Recorded lifecycle")
        assert region.evaluate("(panel) => panel.scrollWidth <= panel.clientWidth")
        destination = os.environ.get("TARGET_COMPARE_SCREENSHOTS")
        if destination:
            region.screenshot(
                path=str(Path(destination) / f"compare-lifecycle-{width}.png")
            )

        swap = page.locator("#swap-runs")
        swap.focus()
        page.keyboard.press("Enter")
        expect(left).to_have_text("Execution started · Event #8")
        expect(right).to_have_text("Run cancelled · Event #4")
        # A failed refresh hides the workspace. The same IDs must restore it.
        refresh = page.locator("#refresh-comparison")
        workspace = page.locator("#compare-workspace")
        placeholder = page.locator("#compare-placeholder")
        jobs_code = 503
        with page.expect_response(
            lambda response: response.url == origin + "/api/jobs"
        ):
            refresh.click()
        expect(placeholder).to_contain_text("Could not load recent runs")
        expect(workspace).not_to_be_visible()
        jobs_code = 200
        with page.expect_response(
            lambda response: response.url == origin + "/api/jobs"
        ):
            refresh.click()
        if os.environ.get("TARGET_COMPARE_RECOVERY_BASELINE"):
            expect(placeholder).to_be_visible()
            expect(workspace).not_to_be_visible()
            page.close()
            continue
        expect(workspace).to_be_visible()
        expect(placeholder).not_to_be_visible()
        expect(page.locator("#baseline-run")).to_have_value(late["id"])
        expect(page.locator("#candidate-run")).to_have_value(early["id"])
        expect(left).to_have_text("Execution started · Event #8")
        expect(right).to_have_text("Run cancelled · Event #4")
        assert refresh.evaluate("(button) => button === document.activeElement")
        if destination:
            page.locator("#compare-view").screenshot(
                path=str(Path(destination) / f"compare-recovered-{width}.png")
            )

        # An updated list can preserve IDs while changing recorded evidence.
        unknown_trace = late | {"events": late["events"][1:]}
        page.evaluate(
            """async jobs => (await import('/compare-view.js')).updateComparison(jobs, 'ready')""",
            [unknown_trace, early],
        )
        expect(status).to_contain_text("Unknown")
        expect(left).to_be_empty()
        expect(right).to_be_empty()
        expect(page.locator("#compare-lifecycle-events")).not_to_be_visible()
        history = []
        with page.expect_response(
            lambda response: response.url == origin + "/api/jobs"
        ):
            refresh.click()
        expect(placeholder).to_contain_text("Two completed runs are needed")
        expect(workspace).not_to_be_visible()
        assert not errors, errors
        assert not unknown, unknown
        page.locator("#logout-button").click()
        expect(page.locator("#signin-panel")).to_be_visible()
        expect(region).to_have_count(0)
        page.close()
    if os.environ.get("TARGET_COMPARE_RECOVERY_BASELINE"):
        print("PASS: reproduced the stuck Compare state after a successful retry.")
    else:
        print("PASS: Compare recovery, lifecycle references, empty state and sign-out.")
