"""Optional Chromium regression: native Planning receipt start-proof control.

Run from repository root with Playwright available:
    TARGET_TEST_CHROMIUM=/path/to/chromium python tests/browser/occurrence_start.py
This test uses mocked API responses. The backend HTTP tests cover authorization.
"""

import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2] / "frontend"
origin = "http://127.0.0.1:38172"
a = "schedule-12345678-9abc-4def-abcd-123456789abc"
b = "schedule-02345678-9abc-4def-abcd-123456789abc"
due = "2026-12-16T08:00:00+00:00"
preview_due = "2026-12-17T08:00:00+00:00"
rule = {"frequency": "daily", "time": "09:00", "timezone": "Europe/Paris"}
inv = {
    "id": "local",
    "name": "Local",
    "hosts": [],
    "groups": {"all": {"host_count": 0, "children": [], "hosts": []}},
}
schedule_a = {
    "id": a,
    "name": "Schedule A",
    "template_id": "none",
    "rule": rule,
    "enabled": True,
}
schedule_b = {
    "id": b,
    "name": "Schedule A",
    "template_id": "none",
    "rule": rule,
    "enabled": True,
}
with sync_playwright() as pw:
    chrome = os.environ.get("TARGET_TEST_CHROMIUM")
    browser = pw.chromium.launch(
        executable_path=chrome,
        args=[
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--no-zygote",
        ],
        timeout=8000,
    )
    page = browser.new_page(
        viewport={
            "width": int(os.environ.get("TARGET_TEST_WIDTH", "390")),
            "height": 960,
        }
    )
    state = {"proof_mode": "exact"}
    requests = []
    proof_calls = []
    role = "viewer"
    errors, unexpected = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
        path = urlparse(request.request.url).path
        if not request.request.url.startswith(origin + "/"):
            unexpected.append(request.request.url)
            return request.abort()
        if request.request.method != "GET":
            unexpected.append(request.request.method + " " + path)
            return request.abort()
        if path.startswith("/api/"):
            requests.append(path)
        if path == "/api/auth/session":
            return request.fulfill(
                json={"user": {"name": "Fixture", "roles": [role]}, "csrf": "mock"}
            )
        if path == "/api/catalog":
            return request.fulfill(
                json={"templates": [], "inventories": [inv], "playbooks": []}
            )
        if path == "/api/jobs":
            return request.fulfill(json=[])
        if path == "/api/schedules":
            return request.fulfill(json={"schedules": [schedule_a, schedule_b]})
        if path.endswith("/preview"):
            return request.fulfill(
                json={
                    "state": "enabled",
                    "occurrences": [preview_due],
                    "collisions": [],
                }
            )
        if path.endswith("/journal") and "start_for" in parse_qs(
            urlparse(request.request.url).query
        ):
            due_arg = parse_qs(urlparse(request.request.url).query)["start_for"][0]
            proof_calls.append((path, due_arg))
            mode = state["proof_mode"]
            if mode == "expired":
                return request.fulfill(status=401, json={"error": "expired"})
            return request.fulfill(
                json={
                    "scheduled_for": preview_due if mode == "wrong_due" else due_arg,
                    "started": None
                    if mode == "unknown"
                    else {
                        "job_id": "job-x" if mode == "wrong_job" else "job-a",
                        "event_id": 41,
                    },
                }
            )
        if path.endswith("/journal"):
            is_first = f"/{a}/" in path
            first = {
                "scheduled_for": due,
                "recorded_at": due,
                "decision": "enqueued" if is_first else "maintenance_window",
                "job_id": "job-a" if is_first else None,
                "receipt": {"job_status": "succeeded", "snapshot_revision": "a" * 64}
                if is_first
                else None,
            }
            return request.fulfill(json={"entries": [first]})
        path = root / ("index.html" if path == "/" else path[1:])
        if not path.is_file():
            path = root / "public" / path.relative_to(root)
        if path.is_file() and path.is_relative_to(root):
            return request.fulfill(path=path)
        unexpected.append(str(path))
        return request.abort()

    page.route("**/*", route)
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    page.clock.install(time=now)
    page.clock.pause_at(now.replace(second=1))
    page.add_init_script("""(() => {
      const json = Response.prototype.json;
      Response.prototype.json = function () {
        const response = this;
        if (window.holdProof && response.url.includes('start_for=')) {
          return new Promise((ok, bad) => { window.releaseProof = () => json.call(response).then(ok,bad); });
        }
        return json.call(this);
      };
      const fetch = window.fetch;
      window.fetch = async (...args) => {
        const r = await fetch(...args);
        if (window.holdHeaders && String(args[0]).includes('start_for=')) {
          return new Promise(ok => { window.releaseHeaders = () => ok(r); });
        }
        return r;
      };
    })()""")
    page.goto(origin + "/#schedules")

    planning = page.locator("#planning-schedule")
    receipt = page.locator("details.planning-receipt").first
    summary = receipt.locator("summary")
    start = receipt.get_by_role("button", name="Check recorded start")
    status = receipt.locator(".receipt-start-evidence [role=status]")
    expect(summary).to_be_visible()
    assert not proof_calls
    summary.focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Tab")
    expect(start).to_be_focused()
    assert start.bounding_box()["height"] >= 44
    assert (
        start.evaluate("(button) => getComputedStyle(button).outlineStyle") == "solid"
    )
    timeline = receipt.get_by_role("button", name="View run timeline")
    assert timeline.bounding_box()["height"] >= 44
    assert receipt.evaluate("(row) => row.scrollWidth <= row.clientWidth")
    before = len(requests)
    page.keyboard.press("Enter")
    expect(status).to_have_text("Start recorded · Event #41")
    assert len(requests) == before + 1 and len(proof_calls) == 1
    assert page.url.endswith("#schedules")
    assert proof_calls[0] == (f"/api/schedules/{a}/journal", due)

    for mode in ("wrong_due", "wrong_job", "unknown"):
        state["proof_mode"] = mode
        start.click()
        expect(status).to_have_text(
            "No unique start could be verified for this occurrence."
        )
    state["proof_mode"] = "exact"
    page.evaluate("window.holdProof = true")
    before = len(proof_calls)
    start.click()
    page.wait_for_function("typeof window.releaseProof === 'function'")
    start.focus()
    page.keyboard.press("Enter")
    assert len(proof_calls) == before + 1
    summary.click()
    expect(start).not_to_be_visible()
    page.evaluate(
        "window.holdProof = false; window.releaseProof(); window.releaseProof = null;"
    )
    summary.click()
    expect(status).to_have_text("")
    start.click()
    expect(status).to_have_text("Start recorded · Event #41")

    state["proof_mode"] = "expired"
    page.evaluate("window.holdHeaders = true")
    start.click()
    page.wait_for_function("typeof window.releaseHeaders === 'function'")
    planning.select_option(b)
    expect(page.get_by_role("button", name="Check recorded start")).to_have_count(0)
    page.evaluate(
        "window.holdHeaders = false; window.releaseHeaders(); window.releaseHeaders = null;"
    )
    expect(planning).to_be_visible()
    planning.select_option(a)
    expect(summary).to_be_visible()
    summary.click()
    before = len(proof_calls)
    start.click()
    expect(page.get_by_role("button", name="Check recorded start")).to_have_count(0)
    assert len(proof_calls) == before + 1
    assert not errors, errors
    assert not unexpected, unexpected
    assert page.url.endswith("#schedules")
    print(
        "PASS browser: native keyboard + single GET; no navigation; exact, wrong due/job, unknown; repeated click; stale body on collapse; stale 401 on schedule switch; live 401"
    )
    browser.close()
