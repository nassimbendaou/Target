"""Read-only, same-origin desktop/mobile Chrome smoke test (synthetic API fixtures)."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import threading
from urllib.parse import urlencode, urlsplit
from playwright.sync_api import sync_playwright, expect

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_): pass

server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=Path("frontend/dist").resolve()))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}/"
a = "schedule-11111111-1111-4111-8111-111111111111"
b = "schedule-22222222-2222-4222-8222-222222222222"
due = "2026-12-20T08:30:00+00:00"
case = lambda ident, at=due: "#schedules?" + urlencode({"schedule_id":ident,"scheduled_for":at})
schedules = [{"id":x,"name":"Synthetic " + n,"enabled":True,"version":1,"rule":{"timezone":"UTC","frequency":"daily","time":"08:30"},"template_name":"Fixture"} for x,n in [(a,"A"),(b,"B")]]
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ["TGT053_CHROMIUM"], args=["--no-sandbox"])
    for viewport in ({"width": 1440, "height": 960}, {"width": 390, "height": 844}):
        page = browser.new_page(viewport=viewport)
        errors=[]; requests=[]; delayed=[]; controls={"hold":False,"expired":False}
        page.on("pageerror", lambda error: errors.append(str(error)))
        def route(r):
            url=urlsplit(r.request.url)
            if (url.scheme, url.netloc) != ("http", f"127.0.0.1:{server.server_port}"):
                errors.append("Unexpected off-origin browser request")
                return r.abort()
            path=url.path
            if not path.startswith("/api/"):
                return r.continue_()
            requests.append((r.request.method,path))
            if path == "/api/auth/session": data={"csrf":"synthetic","user":{"name":"Fixture Viewer","roles":["viewer"]}}
            elif path == "/api/catalog": data={"templates":[],"inventories":[]}
            elif path == "/api/jobs": data=[]
            elif path == "/api/schedules": data={"schedules":schedules}
            elif path.endswith("/preview"): data={"state":"enabled","occurrences":[]}
            elif path.endswith("/journal"):
                if controls["expired"]:
                    return r.fulfill(status=401,json={})
                data={"entries":[{"scheduled_for":due,"recorded_at":due,"decision":"worker_busy" if a in path else "maintenance_window"}]}
                if controls["hold"] and a in path:
                    delayed.append((r,data)); return
            else: return r.fulfill(status=404,json={})
            return r.fulfill(status=200,json=data)
        page.route("**/*",route)
        page.goto(base+case(a))
        exact=page.locator("#planning-journal > li")
        expect(exact).to_have_count(1)
        expect(exact).to_contain_text("Worker busy")
        expect(exact.locator("details")).to_have_attribute("open","")
        expect(page.get_by_role("link",name="Back to Planning")).to_be_visible()
        page.get_by_role("link",name="Back to Planning").focus()
        page.keyboard.press("Enter")
        expect(page).to_have_url(base+"#schedules")
        expect(exact).to_have_count(1)
        page.locator("details.planning-receipt summary").focus()
        page.keyboard.press("Enter")
        page.get_by_role("link",name="Open exact receipt due " + due).focus()
        page.keyboard.press("Enter")
        expect(exact).to_contain_text("Worker busy")
        page.evaluate("h => location.hash = h",case(b))
        expect(exact).to_contain_text("Maintenance window")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.go_back()
        expect(exact).to_contain_text("Worker busy")
        page.go_forward()
        expect(exact).to_contain_text("Maintenance window")
        page.evaluate("h => location.hash = h",case(b,"2026-12-21T08:30:00+00:00"))
        expect(page.locator("#planning-status")).to_have_text("Receipt unavailable.")
        expect(exact).to_have_count(0)
        page.evaluate("h => location.hash = h",case(b)+"&schedule_id="+b)
        expect(page.locator("#planning-status")).to_have_text("Receipt unavailable.")
        controls["hold"]=True
        page.evaluate("h => location.hash = h",case(a))
        page.wait_for_function("document.querySelector('#planning-status').textContent === 'Loading receipt…'")
        for _ in range(20):
            if delayed: break
            page.wait_for_timeout(20)
        assert delayed
        page.evaluate("h => location.hash = h",case(b))
        expect(exact).to_contain_text("Maintenance window")
        delayed[0][0].fulfill(status=200,json=delayed[0][1])
        expect(exact).to_contain_text("Maintenance window")
        controls["expired"]=True; controls["hold"]=False
        page.evaluate("h => location.hash = h",case(a))
        expect(page.locator("#receipt-signin-status")).to_be_visible()
        expect(page.locator("#schedules-view")).to_be_hidden()
        expect(exact).to_have_count(0)
        assert all(method == "GET" for method,_ in requests), requests
        assert not errors, errors
        print(f"Chromium {viewport['width']} OK: keyboard, scope, missing, duplicate, late navigation, expired session, read-only.")
        page.close()
    browser.close()
server.shutdown()
