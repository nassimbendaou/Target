"""Mocked Chromium integration for the receipt passage-search component."""

import os
from time import monotonic
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

origin = "http://127.0.0.1:38070"
app = Path(__file__).resolve().parents[2] / "frontend"
due = "2026-04-06T09:00:00+00:00"
schedule = "schedule-12345678-9abc-4def-abcd-123456789abc"
endpoint = f"/api/schedules/{schedule}/passages"
job_id = "12345678-9abc-4def-abcd-123456789abc"
html = f"""
<!doctype html><html lang="en"><title>Mock receipt</title>
<body><main><details id="receipt" open><summary>Occurrence receipt</summary><h3 id="decision" tabindex="-1">Recorded decision</h3></details></main>
<script type="module">
import {{ createPassagesView }} from '/passages-view.js';
const receipt = document.querySelector('#receipt');
window.expirations = 0;
receipt.append(createPassagesView({{
  receipt,
  api: async (url, {{ acceptResponse, ...options }}) => {{
    const response = await fetch(url, options);
    if (!acceptResponse()) throw Error('Stale request');
    if (response.status === 401) window.expirations++;
    return response;
  }},
  scheduleId: '{schedule}',
  entry: {{ scheduled_for: '{due}', job_id: '{job_id}' }},
  decision: document.querySelector('#decision'),
  openRun: (id, event) => {{
    if (id !== '{job_id}' || event !== 8) throw Error('Wrong navigation target');
    return new Promise(resolve => {{ window.finishNavigation = resolve; }});
  }},
}}));
</script>
</body></html>
"""


def result(mode, label):
    passage = {"kind": "decision", "title": label, "text": label}
    if label in {"Original evidence", "Historical citation"}:
        passage |= {"kind": "run_event", "job_id": job_id, "event_id": 8}
    return {"mode": mode, "passages": [passage]}


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("TARGET_TEST_CHROMIUM"))
    page = browser.new_page()
    requests, pending, errors, unexpected = [], [], [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(request):
        path = urlparse(request.request.url).path
        if not request.request.url.startswith(origin + "/"):
            unexpected.append(request.request.url)
            return request.abort()
        if path == "/":
            return request.fulfill(content_type="text/html", body=html)
        if path == "/passages-view.js":
            return request.fulfill(path=app / "passages-view.js")
        if path == "/favicon.ico":
            return request.fulfill(status=204)
        if path == endpoint and request.request.method == "POST":
            requests.append(request.request.post_data_json)
            pending.append(request)
            return
        unexpected.append(path)
        request.abort()

    def turn(received, label, mode="reranked", response_status=200):
        # The request event may have fired before its intercepted route is queued.
        deadline = monotonic() + 5
        while len(pending) < received and monotonic() < deadline:
            page.wait_for_timeout(20)
        assert len(pending) >= received, requests
        pending[received - 1].fulfill(status=response_status, json=result(mode, label))

    page.route("**/*", route)
    page.goto(origin)
    search = page.get_by_role("searchbox", name="Search receipt evidence")
    submit = page.get_by_role("button", name="Find passages")
    retry = page.get_by_role("button", name="Search by keywords")
    status = page.get_by_role("status").first
    search.fill("  annulation  ")
    submit.click()
    turn(1, "Original evidence")
    expect(status).to_contain_text("Model reordered keyword matches")
    assert requests[0] == {"scheduled_for": due, "query": "annulation"}

    submit.focus()
    page.keyboard.press("Tab")
    expect(retry).to_be_focused()
    page.keyboard.press("Enter")
    turn(2, "Untrusted error body", response_status=500)
    expect(status).to_contain_text("previous suggestions are unchanged")
    expect(page.get_by_text("Original evidence", exact=True).first).to_be_visible()
    expect(retry).to_be_focused()
    page.get_by_role("button", name="Open run event", exact=True).click()
    page.evaluate("window.finishNavigation(false)")
    expect(
        page.get_by_text("Could not open event #8 in Jobs.", exact=False)
    ).to_be_visible()
    expect(status).to_contain_text("previous suggestions are unchanged")
    retry.focus()
    page.keyboard.press("Enter")
    turn(3, "Keyword evidence", mode="lexical")
    expect(status).to_contain_text("Keyword search")
    expect(retry).to_have_count(0)
    expect(search).to_be_focused()
    assert requests[1] == requests[2] == requests[0] | {"keyword_only": True}

    # Editing invalidates both the request in flight and its retry affordance.
    search.fill("worker busy")
    submit.click()
    turn(4, "Second ordered result")
    retry.click()
    expect(status).to_have_text("Searching by keywords…")
    search.fill("maintenance")
    expect(retry).to_have_count(0)
    # Dispatch the newer request before allowing the prior keyword response.
    submit.click()
    turn(6, "Fresh evidence", mode="lexical")
    turn(5, "Stale evidence", mode="lexical")
    expect(page.get_by_text("Fresh evidence", exact=True).first).to_be_visible()
    expect(page.get_by_text("Stale evidence", exact=True)).to_have_count(0)
    assert requests[4]["keyword_only"] is True
    assert requests[5] == {"scheduled_for": due, "query": "maintenance"}

    search.fill("unknown mode")
    submit.click()
    turn(7, "Unexpected evidence", mode="unrecognized")
    expect(status).to_have_text("Passage search unavailable. Try again.")
    expect(page.get_by_text("Unexpected evidence", exact=True)).to_have_count(0)
    search.fill("historical run")
    submit.click()
    turn(8, "Historical citation", mode="lexical")
    jump = page.get_by_role("button", name="Open run event", exact=True)
    jump.click()
    page.evaluate("window.finishNavigation(false)")
    unavailable = page.get_by_text(
        "Could not open event #8 in Jobs. The receipt citation is still shown.",
        exact=True,
    )
    expect(unavailable).to_be_visible()
    expect(status).to_contain_text("Keyword search")
    expect(page.get_by_text("Historical citation", exact=True).first).to_be_visible()

    jump.click()
    search.fill("different question")
    submit.click()
    turn(9, "Newer answer", mode="lexical")
    page.evaluate("window.finishNavigation(false)")
    expect(unavailable).to_have_count(0)
    expect(page.get_by_text("Newer answer", exact=True).first).to_be_visible()
    search.fill("pending takeover")
    submit.click()
    expect(retry).to_be_visible()
    retry.focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    turn(11, "Immediate keywords", mode="lexical")
    expect(search).to_be_focused()
    turn(10, "Stale ranker response", response_status=401)
    expect(page.get_by_text("Immediate keywords", exact=True).first).to_be_visible()
    expect(page.get_by_text("Stale ranker response", exact=True)).to_have_count(0)
    assert page.evaluate("window.expirations") == 0
    assert len(requests) == 11
    assert requests[10] == requests[9] | {"keyword_only": True}

    search.fill("active expiry")
    submit.click()
    turn(12, "Synthetic expired response", response_status=401)
    expect(status).to_have_text("Passage search unavailable. Try again.")
    assert page.evaluate("window.expirations") == 1
    assert not errors, errors
    assert not unexpected, unexpected
    print(
        "PASS: explicit ranking, keyword retry, keyboard recovery and stale responses."
    )
