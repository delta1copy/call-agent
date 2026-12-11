#!/usr/bin/env python3
"""
Plivo inbound telephony adapter for Charan's calling agent.

STATUS: UNTESTED LIVE. There is no Plivo account, no phone number and no
real call has ever passed through this file. The local self-test at the
bottom only simulates webhook POSTs and checks the XML we return.

What it is
----------
A stdlib-only (http.server, no pip installs) webhook server that Plivo
calls when a customer dials a rented India number. It answers with
Plivo XML (<Speak> + <GetInput>) and walks a simple rule flow that
mirrors the browser demo in ../index.html:

    disclosure -> intent (appointment / enquiry) -> name -> need
    -> preferred time -> confirm (say yes, or press 1) -> save lead

Confirmed leads are appended as JSON lines to LEADS_FILE.

Hard limits / honest warnings
-----------------------------
* INBOUND ONLY. This file contains no outbound dialling code and must
  never be used for cold calls. In India promotional AI calls need a
  registered 140-series number, DLT, consent and DND scrubbing
  (see README.md).
* COST TRAP: <GetInput inputType="speech"> uses Plivo ASR, priced in
  the plan at Rs1.70 / 15 seconds = Rs6.80/min if continuous -- far
  more than the Rs0.38/min phone line. This adapter is a bridge/test
  shape only. The production path is Pipecat + Sarvam audio streaming
  (README.md), not long calls on Plivo ASR.
* Rule flow only: no LLM, no barge-in, no natural Telugu. Speech
  language defaults to en-IN and MUST be verified against Plivo's
  supported ASR languages before any live use.
* Sessions are in memory: a restart drops calls in progress. One
  process only; not production scaling.
* Security before live use: implement Plivo webhook signature
  validation, serve over HTTPS behind a reverse proxy, and keep the
  server in India (Plivo media anchoring). WEBHOOK_SECRET below is a
  basic shared-token gate, not a substitute for signatures.
* Caller numbers/transcripts are personal data (DPDP): collect only
  what the business needs, protect LEADS_FILE, delete on request.

Environment variables (no secrets in code, ever)
------------------------------------------------
  PORT              listen port            (default 8080)
  HOST              listen address         (default 127.0.0.1)
  PUBLIC_BASE_URL   e.g. https://calls.example.in  (required live;
                    Plivo GetInput action must be a full URL. If unset,
                    derived from the Host header -- local test only)
  BUSINESS_NAME     spoken business name   (default "our business")
  ASR_LANGUAGE      GetInput language      (default en-IN, verify!)
  LEADS_FILE        JSONL output path      (default ./leads.jsonl)
  WEBHOOK_SECRET    optional shared token; if set, every webhook URL
                    must carry ?k=<token> (action URLs add it for you)
  PLIVO_AUTH_ID / PLIVO_AUTH_TOKEN
                    Reserved for future Plivo REST/signature work.
                    Inbound XML does not need them, so this file does
                    not read them. Never paste them into code or chat.

Plivo console wiring (when an account exists -- see README.md)
---------------------------------------------------------------
  Application Answer URL : POST  {PUBLIC_BASE_URL}/answer
  Application Hangup URL : POST  {PUBLIC_BASE_URL}/hangup

Run
---
  python3 plivo_server.py            # serve
  python3 plivo_server.py --self-test
"""

import json
import os
import secrets
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse
from xml.sax.saxutils import escape

# ---------------------------------------------------------------- state
_sessions: dict = {}
_lock = threading.Lock()

PROMPTS = {
    "intent": "Do you want to book an appointment, or is this an enquiry? Please say appointment or enquiry.",
    "name": "May I know your name?",
    "need": "What do you need help with? Please say it in a few words.",
    "time": "What day and time suits you best?",
}
NEXT = {"intent": "name", "name": "need", "need": "time", "time": "confirm"}
APPOINTMENT_WORDS = ("appointment", "book", "slot", "visit", "doctor", "consult")
YES_WORDS = ("yes", "correct", "right", "ok", "okay", "sure", "sare", "avunu")
NO_WORDS = ("no", "wrong", "cancel", "kadhu", "kadu")


def cfg(name, default=""):
    return os.environ.get(name, default).strip()


# ---------------------------------------------------------------- XML
def xml_response(inner: str) -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>'.encode()


def speak(text: str) -> str:
    return f"<Speak>{escape(text)}</Speak>"


def ask(base: str, step: str, prompt: str, input_type: str = "speech") -> bytes:
    """One <GetInput> question. After the element Plivo continues to the
    next element only if no input arrived, so a trailing <Redirect>-less
    goodbye would cut the retry logic -- instead the action URL is also
    hit on timeout by Plivo in most configs; UNTESTED LIVE, verify the
    no-input behaviour in the first real test call and adjust."""
    action = f"{base}/step?step={quote(step)}"
    if cfg("WEBHOOK_SECRET"):
        action += f"&k={quote(cfg('WEBHOOK_SECRET'))}"
    lang = escape(cfg("ASR_LANGUAGE", "en-IN"), {'"': "&quot;"})
    inner = (
        f'<GetInput action="{escape(action, {chr(34): "&quot;"})}" method="POST" '
        f'inputType="{input_type}" language="{lang}" executionTimeout="15" '
        f'speechEndTimeout="auto" numDigits="1" finishOnKey="#">'
        f"{speak(prompt)}</GetInput>"
        + speak("Sorry, I did not hear anything. Please call again. Goodbye.")
    )
    return xml_response(inner)


def goodbye(text: str) -> bytes:
    return xml_response(speak(text))


# ---------------------------------------------------------------- flow
def session_for(params: dict) -> dict:
    call_id = params.get("CallUUID") or "unknown-call"
    with _lock:
        s = _sessions.setdefault(call_id, {
            "call_uuid": call_id,
            "from": params.get("From", ""),
            "to": params.get("To", ""),
            "answers": {},
            "retries": {},
            "saved": False,
        })
        # Keep caller number if a later webhook carries it.
        s["from"] = s["from"] or params.get("From", "")
        return s


def handle_answer(base: str, params: dict) -> bytes:
    session_for(params)
    business = cfg("BUSINESS_NAME", "our business")
    disclosure = (
        f"Hello, thank you for calling {business}. "
        "I am an AI assistant, not a human. This call may be recorded "
        "and your answers will be saved so the team can help you. "
        "If you do not agree, please hang up now. "
    )
    return ask(base, "intent", disclosure + PROMPTS["intent"])


def confirm_prompt(s: dict) -> str:
    a = s["answers"]
    kind = "appointment request" if a.get("intent") == "appointment" else "enquiry"
    return (
        f"Please confirm. {kind} for {a.get('name', '')}. "
        f"Need: {a.get('need', '')}. Preferred time: {a.get('time', '')}. "
        "Say yes or press 1 to save. Say no or press 2 to cancel. "
        "This is a request only; the team will confirm with you."
    )


def save_lead(s: dict) -> None:
    if s["saved"]:
        return
    record = {
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "plivo-inbound-UNTESTED",
        "call_uuid": s["call_uuid"],
        "from": s["from"],
        "to": s["to"],
        **s["answers"],
        "status": "request_only_not_confirmed_booking",
    }
    path = cfg("LEADS_FILE", "leads.jsonl")
    with _lock:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        s["saved"] = True


def handle_step(base: str, step: str, params: dict) -> bytes:
    s = session_for(params)
    speech = (params.get("Speech") or "").strip()
    digits = (params.get("Digits") or "").strip()

    if step not in NEXT and step != "confirm":
        return goodbye("Sorry, something went wrong. Please call again.")

    if not speech and not digits:
        s["retries"][step] = s["retries"].get(step, 0) + 1
        if s["retries"][step] > 1:
            return goodbye("Sorry, I could not hear you. Please call again. Goodbye.")
        prompt = confirm_prompt(s) if step == "confirm" else PROMPTS[step]
        kind = "dtmf speech" if step == "confirm" else "speech"
        return ask(base, step, "Sorry, I did not hear that. " + prompt, kind)

    if step == "confirm":
        low = speech.lower()
        if digits == "1" or (any(w in low.split() for w in YES_WORDS) and digits != "2"):
            save_lead(s)
            return goodbye(
                "Thank you. Your request is saved. The team will contact "
                "you to confirm. Goodbye.")
        if digits == "2" or any(w in low.split() for w in NO_WORDS):
            return goodbye("Okay, nothing is saved. Thank you for calling. Goodbye.")
        return ask(base, "confirm", "Please say yes or press 1, or say no or press 2. "
                   + confirm_prompt(s), "dtmf speech")

    if step == "intent":
        s["answers"]["intent"] = (
            "appointment" if any(w in speech.lower() for w in APPOINTMENT_WORDS)
            else "enquiry")
    else:
        s["answers"][step] = speech[:300]  # cap: webhook text is untrusted

    nxt = NEXT[step]
    if nxt == "confirm":
        return ask(base, "confirm", confirm_prompt(s), "dtmf speech")
    return ask(base, nxt, PROMPTS[nxt])


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Path only: the full request line would leak ?k=WEBHOOK_SECRET,
        # and caller numbers never belong in logs.
        sys.stderr.write(f"{self.command} {urlparse(self.path).path}\n")

    def _send(self, code: int, body: bytes, ctype="text/xml; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path == "/health":
            self._send(200, b'{"ok": true, "live_tested": false}',
                       "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        secret = cfg("WEBHOOK_SECRET")
        if secret and not secrets.compare_digest(query.get("k", ""), secret):
            return self._send(403, b"forbidden", "text/plain")
        length = min(int(self.headers.get("Content-Length") or 0), 65536)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        params = {k: v[0] for k, v in parse_qs(raw).items()}
        base = cfg("PUBLIC_BASE_URL").rstrip("/") or f"http://{self.headers.get('Host', 'localhost')}"
        try:
            if url.path == "/answer":
                body = handle_answer(base, params)
            elif url.path == "/step":
                body = handle_step(base, query.get("step", ""), params)
            elif url.path == "/hangup":
                with _lock:
                    _sessions.pop(params.get("CallUUID", ""), None)
                body = xml_response("")
            else:
                return self._send(404, b"not found", "text/plain")
        except Exception:  # never leak a stack trace to the carrier
            body = goodbye("Sorry, something went wrong. Please call again.")
        self._send(200, body)


def serve():
    host, port = cfg("HOST", "127.0.0.1"), int(cfg("PORT", "8080"))
    print(f"Plivo adapter (UNTESTED LIVE, inbound only) on {host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


# ---------------------------------------------------------------- test
def self_test() -> int:
    """Simulate Plivo webhook POSTs locally. No network beyond localhost,
    no Plivo account, no real call, fake caller number."""
    import tempfile
    import urllib.request
    import xml.etree.ElementTree as ET
    from urllib.parse import urlencode

    tmp = tempfile.mkdtemp(prefix="plivo-test-")
    os.environ["LEADS_FILE"] = os.path.join(tmp, "leads.jsonl")
    os.environ["BUSINESS_NAME"] = "Test Clinic & Co"  # & checks XML escaping
    os.environ.pop("WEBHOOK_SECRET", None)
    os.environ.pop("PUBLIC_BASE_URL", None)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    checks = []

    def post(path, **fields):
        data = urlencode({"CallUUID": "test-1", "From": "910000000000",
                          "To": "918000000000", **fields}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data)
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read().decode()
        return body, ET.fromstring(body)  # raises if XML invalid

    def check(name, ok):
        checks.append((name, bool(ok)))
        print(f"{'PASS' if ok else 'FAIL'}  {name}")

    try:
        body, root = post("/answer")
        check("answer: AI+recording disclosure", "AI assistant, not a human" in body
              and "may be recorded" in body)
        check("answer: GetInput speech -> /step?step=intent",
              root.find("GetInput") is not None
              and "step=intent" in root.find("GetInput").get("action")
              and root.find("GetInput").get("inputType") == "speech")
        check("answer: business name XML-escaped", "Test Clinic &amp; Co" in body)

        body, _ = post("/step?step=intent", Speech="I want to book an appointment")
        check("intent appointment -> asks name", "your name" in body)
        body, _ = post("/step?step=name", Speech="")          # empty: retry
        check("empty input retries once", "did not hear that" in body)
        body, _ = post("/step?step=name", Speech="Priya <script>")
        check("name -> asks need", "help with" in body)
        body, _ = post("/step?step=need", Speech="dental checkup")
        check("need -> asks time", "day and time" in body)
        body, root = post("/step?step=time", Speech="tomorrow 5 pm")
        check("time -> confirm (dtmf speech, request-only wording)",
              root.find("GetInput").get("inputType") == "dtmf speech"
              and "request only" in body and "&lt;script&gt;" in body)
        body, _ = post("/step?step=confirm", Digits="1")
        check("press 1 -> saved goodbye", "request is saved" in body)
        leads = [json.loads(x) for x in open(os.environ["LEADS_FILE"])]
        check("lead JSONL: 1 record, right fields, not a confirmed booking",
              len(leads) == 1 and leads[0]["intent"] == "appointment"
              and leads[0]["need"] == "dental checkup"
              and leads[0]["status"] == "request_only_not_confirmed_booking")
        post("/step?step=confirm", Digits="1")  # duplicate webhook
        check("duplicate confirm does not double-save",
              len(open(os.environ["LEADS_FILE"]).readlines()) == 1)

        # Second caller: enquiry, then cancels -> nothing saved
        def post2(path, **f):
            data = urlencode({"CallUUID": "test-2", "From": "910000000001", **f}).encode()
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data)
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.read().decode()
        post2("/answer"); post2("/step?step=intent", Speech="price enquiry")
        post2("/step?step=name", Speech="Ravi"); post2("/step?step=need", Speech="fees")
        post2("/step?step=time", Speech="evening")
        body = post2("/step?step=confirm", Speech="no")
        check("cancel -> nothing saved", "nothing is saved" in body
              and len(open(os.environ["LEADS_FILE"]).readlines()) == 1)
        check("unknown step fails safe", "something went wrong" in
              post2("/step?step=bogus", Speech="x"))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            check("health says live_tested false", b'"live_tested": false' in r.read())
    finally:
        server.shutdown()
    passed = sum(ok for _, ok in checks)
    print(f"\n{passed}/{len(checks)} local checks passed. "
          "UNTESTED LIVE: no Plivo account, no real call.")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else serve())
