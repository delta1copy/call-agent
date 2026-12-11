#!/usr/bin/env python3
"""Optional headless-browser check (needs Playwright + Chromium; the
backend itself needs nothing but Python). Starts the server on a free
localhost port with a temp DB, drives the real page by typing a Roman
Telugu call, and checks the call lands in the backend DB. Also checks
file:// still loads with no backend. Speech synthesis is mocked; no mic,
no real call."""
import json
import os
import sys
import tempfile
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("ADMIN_TOKEN", None)
from server import INDEX_HTML, make_server  # noqa: E402

MOCK = """
window.__spoken = [];
class FakeUtterance { constructor(text){ this.text=text; } }
window.SpeechSynthesisUtterance = FakeUtterance;
Object.defineProperty(window, 'speechSynthesis', {value:{
  getVoices: () => [{name:'Fake Telugu', lang:'te-IN'}],
  speak: u => { window.__spoken.push(u.text); if(u.onend) setTimeout(u.onend, 10); },
  cancel: () => {}, onvoiceschanged: null}});
delete window.SpeechRecognition; delete window.webkitSpeechRecognition;
"""


def main():
    from playwright.sync_api import sync_playwright
    checks = []

    def check(name, ok, detail=""):
        checks.append(bool(ok))
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   " + str(detail)[:300]))

    tmp = tempfile.mkdtemp(prefix="calling-agent-browser-")
    srv = make_server("127.0.0.1", 0, db_path=os.path.join(tmp, "test.db"))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.add_init_script(MOCK)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto("http://127.0.0.1:%d/" % port)
            page.wait_for_timeout(400)
            check("page loads from backend", "Calling Agent" in page.title())
            page.click("#startBtn")
            for msg in ("repu sayamtram 5 ki dental appointment kavali", "na peru Ramesh",
                        "98765 43210", "sare avunu"):
                page.fill("#typeBox", msg)
                page.click("#sendBtn")
                page.wait_for_timeout(120)
            page.click("#endBtn")
            page.wait_for_timeout(600)
            check("dashboard shows 1 call / 1 lead / 1 qualified",
                  [page.text_content(s) for s in ("#sCalls", "#sLeads", "#sQual")] == ["1", "1", "1"],
                  [page.text_content(s) for s in ("#sCalls", "#sLeads", "#sQual")])
            check("agent spoke (mocked)", page.evaluate("window.__spoken.length") >= 5)
            with urllib.request.urlopen("http://127.0.0.1:%d/api/calls" % port, timeout=5) as r:
                calls = json.load(r)["calls"]
            check("call saved in backend DB via page fetch",
                  len(calls) == 1 and calls[0]["slots"]["phone"] == "9876543210"
                  and calls[0]["slots"]["name"] == "Ramesh" and calls[0]["qualified"]
                  and len(calls[0]["transcript"]) >= 8, calls)
            page.reload()
            page.wait_for_timeout(500)
            check("reload loads calls from backend", page.text_content("#sCalls") == "1")

            page2 = browser.new_page()
            page2.add_init_script(MOCK)
            page2.on("pageerror", lambda e: errors.append(str(e)))
            page2.goto("file://" + INDEX_HTML)
            page2.wait_for_timeout(300)
            page2.click("#startBtn")
            page2.fill("#typeBox", "dental appointment tomorrow 5 pm")
            page2.click("#sendBtn")
            page2.wait_for_timeout(200)
            check("file:// double-click still works, no backend",
                  "Dental" in (page2.text_content("#transcript") or "")
                  or len(page2.text_content("#transcript") or "") > 50,
                  page2.text_content("#transcript"))
            browser.close()
        check("no page errors", not errors, errors)
    finally:
        srv.shutdown()
        srv.server_close()
    print("\n%d/%d browser checks passed (typed call, mocked speech, no mic)."
          % (sum(checks), len(checks)))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
