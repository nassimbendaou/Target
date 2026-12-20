"""Built Target app smoke in real Chromium; only synthetic local HTTP responses."""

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
            keyword = page.get_by_role("button", name="Search by keywords")
            signin = page.locator("#signin-panel")

            def wait_pending(count):
                for _ in range(250):
                    if len(pending) >= count:
                        return
                    page.wait_for_timeout(20)
                raise AssertionError(
                    f"Expected {count} intercepted requests, received {len(pending)}"
                )

            def start(query):
                search.fill(query)
                submit.click()

            def takeover():
                expect(keyword).to_be_visible()
                search.focus()
                page.keyboard.press("Tab")
                expect(keyword).to_be_focused()
                page.keyboard.press("Enter")
                page.keyboard.press("Enter")

            def respond(i, body, status=200):
                route = pending[i]
                with page.expect_response(
                    lambda r: r.request == route.request
                ) as response:
                    route.fulfill(status=status, json=body)
                assert response.value.finished() is None

            page.goto(origin + receipt(a))
            expect(search).to_be_visible()
            start("  worker busy  ")
            wait_pending(1)
            takeover()
            wait_pending(2)
            expected_a = (
                f"/api/schedules/{a}/passages",
                {"scheduled_for": due, "query": "worker busy"},
            )
            assert requests == [
                expected_a,
                (expected_a[0], expected_a[1] | {"keyword_only": True}),
            ]
            respond(1, evidence("Synthetic keyword A"))
            expect(
                page.get_by_text("Synthetic keyword A", exact=True).first
            ).to_be_visible()
            expect(search).to_be_focused()

            # An actual HTTP 401 to the superseded request must not expire the active app session.
            respond(0, {"error": "Synthetic superseded 401"}, status=401)
            expect(signin).to_be_hidden()
            expect(
                page.get_by_text("Synthetic keyword A", exact=True).first
            ).to_be_visible()

            start("scope A pending")
            wait_pending(3)
            page.evaluate("hash => location.hash = hash", receipt(b))
            expect(page.locator("#planning-schedule")).to_have_value(b)
            expect(search).to_be_visible()
            expect(page.get_by_text("Synthetic keyword A", exact=True)).to_have_count(0)
            start("scope B fresh")
            wait_pending(4)
            assert requests[2][0] == f"/api/schedules/{a}/passages"
            assert requests[3] == (
                f"/api/schedules/{b}/passages",
                {"scheduled_for": due, "query": "scope B fresh"},
            )
            respond(3, evidence("Synthetic keyword B"))
            respond(2, evidence("Synthetic stale A", "reranked"))
            expect(
                page.get_by_text("Synthetic keyword B", exact=True).first
            ).to_be_visible()
            expect(page.get_by_text("Synthetic stale A", exact=True)).to_have_count(0)

            # A 401 on the active keyword request does clear auth via the real app API.
            start("keyword expiry")
            wait_pending(5)
            takeover()
            wait_pending(6)
            assert requests[5] == (
                requests[4][0],
                requests[4][1] | {"keyword_only": True},
            )
            respond(5, {"error": "Synthetic active 401"}, status=401)
            expect(signin).to_be_visible()
            expect(page.locator("#schedules-view")).to_be_hidden()
            respond(4, evidence("Synthetic stale after expiry", "reranked"))
            expect(signin).to_be_visible()
            expect(
                page.get_by_text("Synthetic stale after expiry", exact=True)
            ).to_have_count(0)
            assert len(requests) == 6 and not errors, (requests, errors)
            print(
                f"Chromium {width}px: keyword takeover, same query/receipt, keyboard, stale success/401, active expiry."
            )
            page.close()
        browser.close()
    server.shutdown()
