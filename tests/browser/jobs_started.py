"""Check recorded start timestamps with fully intercepted Chromium requests."""

from pathlib import Path
import os
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2] / "frontend"
SCREENSHOTS = os.environ.get("TARGET_TEST_SCREENSHOTS")
created = "2026-12-01T10:00:00Z"
started = "2026-12-01T11:00:00Z"
template = {
    "id": "smoke",
    "name": "Test",
    "group": "QA",
    "kind": "builtin",
    "inventory": {"id": "local", "name": "Local"},
    "target_group": "control",
    "target_hosts": ["localhost"],
}


def run(title, status, start, events):
    return {
        "id": title,
        "status": status,
        "created_at": created,
        "started_at": start,
        "finished_at": None,
        "output": "",
        "return_code": None,
        "events": events,
        "template": dict(template, name=title),
    }


rows = [
    run("Queued fixture", "queued", None, []),
    run(
        "Interrupted fixture",
        "failed",
        None,
        [{"id": 1, "event": "interrupted", "occurred_at": created}],
    ),
    run("Started fixture", "succeeded", started, []),
]
api = {
    "/api/auth/session": {"user": {"name": "Fixture", "roles": ["viewer"]}},
    "/api/catalog": {
        "templates": [],
        "playbooks": [],
        "inventories": [
            {
                "name": "Local",
                "hosts": [],
                "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
            }
        ],
    },
    "/api/jobs": rows,
}
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    for width in (1440, 390):
        page = browser.new_page(
            viewport={"width": width, "height": 920}, locale="en-US", timezone_id="UTC"
        )

        def serve(route):
            r = route.request
            path = (
                r.url.removeprefix("http://127.0.0.1:38796")
                .split("?", 1)[0]
                .split("#", 1)[0]
            )
            if r.method != "GET" or not r.url.startswith("http://127.0.0.1:38796/"):
                return route.abort()
            if path in api:
                return route.fulfill(json=api[path])
            file = ROOT / (path.lstrip("/") or "index.html")
            if file.is_file() and ROOT in file.resolve().parents:
                return route.fulfill(path=file)
            return route.fulfill(status=404, body="")

        page.route("**/*", serve)
        page.goto("http://127.0.0.1:38796/#jobs")
        tables = page.locator("#jobs-body").locator("..")
        headers = tables.locator("thead th").all_text_contents()
        idx = headers.index("Started")
        formatted = lambda s: page.evaluate(
            "(s)=>new Date(s).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})",
            s,
        )
        expected = ["Start not recorded"] * 2
        expected.append(formatted(started))
        for fixture, value in zip(rows, expected):
            row = tables.locator("tbody tr").filter(has_text=fixture["id"])
            row.wait_for()
            actual = row.locator("td").nth(idx).inner_text()
            assert actual == value, (width, fixture["id"], actual, value)
            print(width, fixture["id"], actual)
        if SCREENSHOTS:
            page.screenshot(
                path=Path(SCREENSHOTS) / f"started-{width}.png", full_page=True
            )
        page.close()
