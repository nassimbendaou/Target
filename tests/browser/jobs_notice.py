import os
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

"""Verify job feedback in Chromium with fully intercepted HTTP; no server or jobs."""

root = Path(__file__).resolve().parents[2] / "frontend"
base = "http://127.0.0.1:38167"
chrome = os.environ.get("TARGET_TEST_CHROMIUM")
tpl = {
    "id": "demo",
    "name": "Local demo",
    "available": True,
    "group": "Control",
    "inventory": {"id": "local", "name": "Local"},
    "target_group": "all",
    "target_hosts": ["localhost"],
}
job = {
    "id": "11111111-2222-4333-8444-555555555555",
    "template": tpl,
    "status": "running",
    "return_code": None,
    "events": [],
    "output": "",
}
inventory = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=chrome)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    state = {
        "gets": 0,
        "cancels": 0,
        "get_status": 200,
        "post_status": 409,
        "launches": 0,
        "pending": [],
        "hold_cancel": False,
    }
    errors = []
    unknown = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def route(r):
        path = urlparse(r.request.url).path
        if not r.request.url.startswith(base + "/"):
            unknown.append(r.request.url)
            return r.abort()
        if path == "/api/auth/session":
            return r.fulfill(
                json={
                    "user": {"name": "Fixture Operator", "roles": ["operator"]},
                    "csrf": "mock",
                    "can_operate": True,
                }
            )
        if path == "/api/catalog":
            return r.fulfill(
                json={"templates": [tpl], "inventories": [inventory], "playbooks": []}
            )
        if path == "/api/jobs" and r.request.method == "GET":
            state["gets"] += 1
            if state["get_status"] != 200:
                return r.fulfill(
                    status=state["get_status"],
                    json={"error": "Fixture history unavailable"},
                )
            return r.fulfill(json=[job])
        if path == "/api/jobs" and r.request.method == "POST":
            state["launches"] += 1
            return r.fulfill(status=500, json={"error": "Fixture launch rejected"})
        if path == f"/api/jobs/{job['id']}/cancel" and r.request.method == "POST":
            state["cancels"] += 1
            if state["hold_cancel"]:
                state["pending"].append(r)
                return
            return r.fulfill(
                status=state["post_status"],
                json={"error": "Fixture cancellation rejected"}
                if state["post_status"] >= 400
                else {},
            )
        file = root / ("index.html" if path == "/" else path[1:])
        if not file.is_file():
            file = root / "public" / path[1:]
        if file.is_file() and file.is_relative_to(root):
            return r.fulfill(path=file)
        unknown.append(path)
        return r.abort()

    page.route("**/*", route)

    page.goto(base + "/#jobs")
    cancel = page.locator("#cancel-button")
    expect(cancel).to_be_enabled()
    cancel.click()
    alert = page.get_by_text("Fixture cancellation rejected", exact=False)
    expect(alert).to_be_visible(timeout=1200)
    page.evaluate("""() => {
        window.noticeWrites = 0;
        new MutationObserver(records => window.noticeWrites += records.length)
          .observe(document.querySelector('#notice'), {childList:true, subtree:true, characterData:true});
    }""")
    previous = state["gets"]
    page.wait_for_timeout(4500)
    assert state["gets"] >= previous + 2, state
    assert state["cancels"] == 1, state
    assert page.evaluate("window.noticeWrites") == 0
    expect(alert).to_be_visible()
    expect(page.locator("#detail-status")).to_have_text("running")

    state["get_status"] = 500
    page.wait_for_timeout(2400)
    expect(page.get_by_text("Could not load jobs.", exact=False)).to_be_visible()
    expect(alert).to_be_visible()
    state["get_status"] = 200
    page.wait_for_timeout(2400)
    expect(page.get_by_text("Could not load jobs.", exact=False)).to_have_count(0)
    expect(alert).to_be_visible()

    state["hold_cancel"] = True
    cancel.click()
    page.wait_for_timeout(2500)
    assert state["cancels"] == 2 and len(state["pending"]) == 1, state
    expect(cancel).to_be_disabled()
    state["pending"].pop().fulfill(status=200, json={})
    expect(page.get_by_text("Cancellation requested", exact=False)).to_be_visible()
    expect(alert).to_have_count(0)
    expect(page.locator("#detail-status")).to_have_text("running")
    expect(cancel).to_be_enabled()

    cancel.click()
    page.wait_for_timeout(100)
    assert state["cancels"] == 3 and len(state["pending"]) == 1, state
    state["get_status"] = 401
    page.wait_for_timeout(2400)
    expect(page.locator("#signin-panel")).to_be_visible()
    state["pending"].pop().fulfill(status=200, json={})
    page.wait_for_timeout(200)
    expect(page.locator("#notice")).to_be_empty()
    expect(page.locator("#history-notice")).to_be_empty()

    state["get_status"] = 200
    job["status"] = "succeeded"
    page.reload()
    launch = page.locator("#launch-button")
    expect(launch).to_be_enabled()
    launch.click()
    launch_error = page.get_by_text("Fixture launch rejected", exact=False)
    expect(launch_error).to_be_visible()
    job["status"] = "running"
    page.locator("#refresh-button").click()
    expect(page.locator("#detail-status")).to_have_text("running")
    page.wait_for_timeout(2300)
    expect(launch_error).to_be_visible()
    assert state["launches"] == 1, state
    assert not errors, errors
    assert not unknown, unknown
    print(
        "PASS: mocked Jobs action notices, polls, a11y mutations, retries and session expiry."
    )
