"""Target exact citation navigation with synthetic local HTTP responses only."""

import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import threading
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


with ThreadingHTTPServer(
    ("127.0.0.1", 0),
    functools.partial(Quiet, directory=Path("frontend/dist").resolve()),
) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    authority = f"127.0.0.1:{server.server_port}"
    origin = f"http://{authority}/"
    a = "schedule-11111111-1111-4111-8111-111111111111"
    b = "schedule-22222222-2222-4222-8222-222222222222"
    due = "2026-04-06T09:00:00+00:00"
    schedules = [
        {
            "id": sid,
            "name": label,
            "enabled": True,
            "version": 1,
            "template_name": "Fixture",
            "rule": {"frequency": "daily", "time": "09:00", "timezone": "UTC"},
        }
        for sid, label in ((a, "Synthetic A"), (b, "Synthetic B"))
    ]

    def receipt(sid):
        return "#schedules?" + urlencode({"schedule_id": sid, "scheduled_for": due})

    job_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    job = {
        "id": job_id,
        "status": "succeeded",
        "created_at": due,
        "started_at": due,
        "finished_at": due,
        "output": "",
        "return_code": 0,
        "template": {
            "id": "fixture",
            "name": "Synthetic cited run",
            "group": "QA",
            "kind": "builtin",
            "inventory": {"id": "fixture", "name": "Synthetic local"},
            "target_group": "fixture",
            "target_hosts": [],
        },
        "events": [
            {"id": 7, "event": "queued", "occurred_at": due},
            {"id": 8, "event": "started", "occurred_at": due},
        ],
    }
    passage = {
        "mode": "lexical",
        "passages": [
            {
                "kind": "run_event",
                "job_id": job_id,
                "event_id": 8,
                "title": "Synthetic started citation",
                "text": "Recorded fixture.",
            }
        ],
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["TARGET_TEST_CHROMIUM"])
        for width, height in ((1440, 900), (390, 844)):
            for transition, code in (
                ("current", 200),
                ("leave", 200),
                ("reopen", 200),
                ("leave", 401),
                ("reopen", 401),
                ("current", 401),
            ):
                page = browser.new_page(viewport={"width": width, "height": height})
                errors, pending, searches, job_reads = [], [], [], []
                bootstrap = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.on(
                    "response",
                    lambda r: (
                        bootstrap.append(r)
                        if urlsplit(r.url).path == "/api/jobs"
                        else None
                    ),
                )

                def handle(route):
                    url = urlsplit(route.request.url)
                    if (url.scheme, url.netloc) != ("http", authority):
                        errors.append("Unexpected off-origin request")
                        return route.abort()
                    path = url.path
                    if not path.startswith("/api/"):
                        return route.continue_()
                    method = route.request.method
                    if method == "POST" and path == f"/api/schedules/{a}/passages":
                        searches.append(route.request.post_data_json)
                        return route.fulfill(json=passage)
                    if method != "GET":
                        errors.append(f"Unexpected API method {method} for {path}")
                        return route.abort()
                    if path == "/api/auth/session":
                        data = {
                            "csrf": "synthetic-only",
                            "user": {"name": "Fixture Viewer", "roles": ["viewer"]},
                        }
                    elif path == "/api/catalog":
                        data = {
                            "templates": [],
                            "playbooks": [],
                            "inventories": [
                                {
                                    "name": "Synthetic local",
                                    "hosts": [],
                                    "groups": {
                                        "all": {
                                            "host_count": 0,
                                            "children": [],
                                            "hosts": [],
                                        }
                                    },
                                }
                            ],
                        }
                    elif path == "/api/jobs":
                        job_reads.append(route.request)
                        if len(job_reads) > 1:
                            pending.append(route)
                            return
                        data = []
                    elif path == "/api/schedules":
                        data = {"schedules": schedules}
                    elif path == f"/api/schedules/{a}/preview":
                        data = {"state": "enabled", "occurrences": []}
                    elif path == f"/api/schedules/{a}/journal":
                        data = {
                            "entries": [
                                {
                                    "scheduled_for": due,
                                    "recorded_at": due,
                                    "decision": "enqueued",
                                    "job_id": job_id,
                                }
                            ]
                        }
                    else:
                        errors.append(f"Unexpected API path: {path}")
                        return route.abort()
                    route.fulfill(json=data)

                page.route("**/*", handle)
                page.goto(origin + receipt(a))
                for _ in range(250):
                    notice = page.locator("#notice").text_content() or ""
                    assert not errors, (width, transition, errors)
                    assert "Could not load workflows and inventory" not in notice, (
                        notice
                    )
                    if bootstrap:
                        break
                    page.evaluate("() => new Promise(requestAnimationFrame)")
                assert len(bootstrap) == len(job_reads) == 1, (
                    f"Expected exactly one completed initial Jobs read before citation: {width}px {transition}",
                    len(bootstrap),
                    len(job_reads),
                    errors,
                )
                assert bootstrap[0].status == 200 and bootstrap[0].finished() is None
                search = page.get_by_role("searchbox", name="Search receipt evidence")
                submit = page.get_by_role("button", name="Find passages")
                citation = page.get_by_role("button", name="Open run event")
                signin = page.locator("#signin-panel")
                summary = page.locator(
                    "#planning-journal details.planning-receipt > summary"
                )
                status = page.locator(".receipt-passages [role=status]").first
                query = "same evidence question"

                def validate_citation():
                    search.fill(query)
                    submit.click()
                    expect(citation).to_be_visible()
                    assert searches[-1] == {"scheduled_for": due, "query": query}

                validate_citation()
                citation.focus()
                page.keyboard.press("Enter")
                for _ in range(250):
                    assert not errors, (width, transition, errors)
                    if pending:
                        break
                    page.evaluate("() => new Promise(requestAnimationFrame)")
                assert len(pending) == 1 and len(job_reads) == 2

                if transition == "leave":
                    page.evaluate("location.hash = '#triage'")
                    expect(page.locator("#triage-view")).to_be_visible()
                elif transition == "reopen":
                    summary.click()
                    expect(search).to_be_hidden()
                    expect(status).to_have_text("")
                    summary.click()
                    expect(search).to_be_visible()
                    expect(citation).to_have_count(0)
                    validate_citation()

                route = pending[0]
                body = [job] if code == 200 else {"error": "Synthetic expired 401"}
                with page.expect_response(
                    lambda r: r.request == route.request
                ) as response:
                    route.fulfill(status=code, json=body)
                assert response.value.finished() is None
                page.evaluate(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                )
                target = page.locator('#run-timeline [data-event-id="8"]')
                if transition == "current" and code == 200:
                    expect(page).to_have_url(origin + "#jobs")
                    expect(page.locator("#detail-name")).to_have_text(
                        "Synthetic cited run"
                    )
                    expect(target).to_be_focused()
                    expect(
                        page.locator('#run-timeline [data-event-id="7"]')
                    ).not_to_be_focused()
                elif transition == "current" and code == 401:
                    expect(signin).to_be_visible()
                    expect(page.locator("#schedules-view")).to_be_hidden()
                    expect(target).to_have_count(0)
                else:
                    expect(signin).to_be_hidden()
                    expect(target).to_have_count(0)
                    if transition == "leave":
                        expect(page).to_have_url(origin + "#triage")
                    else:
                        expect(page).to_have_url(origin + receipt(a))
                        expect(citation).to_be_visible()
                assert len(job_reads) == 2 and not errors, (job_reads, errors)
                print(f"Chromium {width}px {transition} HTTP {code}: pass")
                page.close()
        browser.close()
    server.shutdown()
