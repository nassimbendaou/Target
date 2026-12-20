"""Same-key Target receipt lifecycle, with synthetic local HTTP responses only."""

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


def evidence(title, mode="lexical"):
    return {
        "mode": mode,
        "passages": [{"kind": "decision", "title": title, "text": title}],
    }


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

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["TARGET_TEST_CHROMIUM"])
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={"width": width, "height": height})
            requests, pending, errors = [], [], []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def handle(route):
                url = urlsplit(route.request.url)
                if (url.scheme, url.netloc) != ("http", authority):
                    return route.abort()
                path = url.path
                if not path.startswith("/api/"):
                    return route.continue_()
                method = route.request.method
                if method == "POST" and path in (
                    f"/api/schedules/{a}/passages",
                    f"/api/schedules/{b}/passages",
                ):
                    requests.append((path, route.request.post_data_json))
                    pending.append(route)
                    return
                assert method == "GET", f"Unexpected API method: {method}"
                if path == "/api/auth/session":
                    data = {
                        "csrf": "synthetic-only",
                        "user": {"name": "Fixture Viewer", "roles": ["viewer"]},
                    }
                elif path == "/api/catalog":
                    data = {"templates": [], "inventories": []}
                elif path == "/api/jobs":
                    data = []
                elif path == "/api/schedules":
                    data = {"schedules": schedules}
                elif path.endswith("/preview"):
                    data = {"state": "enabled", "occurrences": []}
                elif path.endswith("/journal"):
                    data = {
                        "entries": [
                            {
                                "scheduled_for": due,
                                "recorded_at": due,
                                "decision": "worker_busy",
                            }
                        ]
                    }
                else:
                    raise AssertionError(f"Unexpected API path: {path}")
                route.fulfill(json=data)

            page.route("**/*", handle)
            search = page.get_by_role("searchbox", name="Search receipt evidence")
            submit = page.get_by_role("button", name="Find passages")
            signin = page.locator("#signin-panel")
            summary = page.locator(
                "#planning-journal details.planning-receipt > summary"
            )
            status = page.locator(".receipt-passages [role=status]").first
            query = "same evidence question"

            def start():
                search.fill(query)
                submit.click()

            def goto_receipt(sid):
                page.evaluate("hash => location.hash = hash", receipt(sid))
                expect(page.locator("#planning-schedule")).to_have_value(sid)
                expect(search).to_be_visible()

            def wait_pending(count):
                # Yield to Chrome until Playwright has actually held the request.
                for _ in range(250):
                    if len(pending) >= count:
                        return
                    page.evaluate("() => new Promise(requestAnimationFrame)")
                raise AssertionError(
                    f"Expected {count} held requests, got {len(pending)}"
                )

            def respond(i, title, code=200):
                route = pending[i]
                payload = evidence(title) if code == 200 else {"error": title}
                with page.expect_response(
                    lambda r: r.request == route.request
                ) as response:
                    route.fulfill(status=code, json=payload)
                assert response.value.finished() is None
                # Let the original fetch continuation and body parsing reach the UI.
                # This is not used to order request issuance; each route is held above.
                page.evaluate(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                )

            def fresh(movement, code):
                previous_count = len(requests)
                start()
                wait_pending(previous_count + 1)
                old = previous_count
                expect(status).to_have_text("Searching receipt evidence…")
                movement()
                assert page.url == origin + receipt(a), page.url
                start()
                wait_pending(previous_count + 2)
                new = previous_count + 1
                wanted = (
                    f"/api/schedules/{a}/passages",
                    {"scheduled_for": due, "query": query},
                )
                assert requests[old] == requests[new] == wanted
                newest, stale = f"Newest evidence {new}", f"Stale evidence {old}"
                respond(new, newest)
                newest_view = page.get_by_text(newest, exact=True).first
                expect(newest_view).to_be_visible()
                respond(old, stale, code)
                expect(signin).to_be_hidden()
                expect(newest_view).to_be_visible()
                expect(page.get_by_text(stale, exact=True)).to_have_count(0)
                return newest

            def revisit():
                goto_receipt(b)
                goto_receipt(a)

            def reopen():
                summary.click()
                expect(search).to_be_hidden()
                expect(status).to_have_text("")
                summary.click()
                expect(search).to_be_visible()

            page.goto(origin + receipt(a))
            expect(search).to_be_visible()
            fresh(revisit, 200)
            last_seen = fresh(revisit, 401)
            expect(page.get_by_text(last_seen, exact=True).first).to_be_visible()
            reopen()
            expect(page.get_by_text(last_seen, exact=True)).to_have_count(0)
            fresh(reopen, 200)
            fresh(reopen, 401)

            start()
            wait_pending(9)
            respond(8, "Synthetic active 401", 401)
            expect(signin).to_be_visible()
            expect(page.locator("#schedules-view")).to_be_hidden()
            assert len(requests) == 9 and not errors, (requests, errors)
            print(
                f"Chromium {width}px: same-key A-B-A and close-open fences stale success/401; active 401 signs out."
            )
            page.close()
        browser.close()
    server.shutdown()
