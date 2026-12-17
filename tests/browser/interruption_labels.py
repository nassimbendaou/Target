"""Mocked Chromium regression for neutral interruption labels."""

import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38179"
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
due = "2026-12-17T04:30:00+00:00"


def interrupted(run_id, label, event_id, output, started):
    events = [{"id": event_id - 2, "event": "queued", "occurred_at": due}]
    if started:
        events.append({"id": event_id - 1, "event": "started", "occurred_at": due})
    events.append({"id": event_id, "event": "interrupted", "occurred_at": due})
    return {
        "id": run_id,
        "template": template | {"name": label},
        "status": "failed",
        "created_at": due,
        "started_at": due if started else None,
        "finished_at": due,
        "return_code": None,
        "output": output,
        "events": events,
    }


runs = [
    interrupted(
        "11111111-2222-4333-8444-555555555555",
        "Stopped fixture",
        3,
        "Target stopped before the run started.",
        False,
    ),
    interrupted(
        "22222222-2222-4333-8444-555555555555",
        "Recovered fixture",
        8,
        "Synthetic retained output",
        True,
    ),
]


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 950})
        errors, unknown = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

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
                    return r.fulfill(json=runs)
                file = root / ("index.html" if path == "/" else path[1:])
                if not file.is_file():
                    file = root / "public" / path[1:]
                if file.is_file() and file.is_relative_to(root):
                    return r.fulfill(path=file)
            unknown.append(r.request.url)
            return r.abort()

        page.route("**/*", route)
        page.goto(origin + "/#triage")
        for job in runs:
            card = page.locator(f'[data-triage-run="{job["id"]}"]')
            expect(card).to_contain_text("Target recorded an interruption")
            expect(card).not_to_contain_text("at restart")
            card.get_by_role("button", name="View timeline", exact=False).click()
            expect(page.locator("#detail-name")).to_have_text(job["template"]["name"])
            timeline = page.locator("#run-timeline")
            event = timeline.locator(f'[data-event-id="{job["events"][-1]["id"]}"]')
            expect(event).to_be_visible()
            expect(event).to_contain_text("Run interruption recorded")
            expect(event).not_to_contain_text("at API startup")
            expect(page.locator("#detail-output")).to_have_text(job["output"])
            destination = os.environ.get("TARGET_INTERRUPTION_SCREENSHOTS")
            if destination and job is runs[0]:
                page.locator("#timeline-heading").locator("..").screenshot(
                    path=str(Path(destination) / f"interruption-timeline-{width}.png")
                )
            page.locator('[data-view="triage"]').click()
        assert not errors, errors
        assert not unknown, unknown
        page.close()
    browser.close()
