#!/usr/bin/env python3
"""Automated local tests. Run:  python test_backend.py

Standard library only. Starts the server on a free localhost port with a
temporary SQLite DB, exercises the brain + REST API + simulated Plivo
webhooks, then shuts it down. NO real Plivo account, NO real call, NO
network beyond 127.0.0.1. Fake test phone numbers only.
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["ADMIN_TOKEN"] = "test-admin-token-not-a-real-secret"
os.environ.pop("WEBHOOK_SECRET", None)
os.environ.pop("PUBLIC_BASE_URL", None)
from brain import Brain, extract_date, extract_phone, extract_time  # noqa: E402
from server import make_server  # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   " + str(detail)[:300]))


# ------------------------------------------------- brain unit checks
NOW = date(2026, 12, 12)  # Saturday, same fixed clock as ../test_brain.js


def brain(cfg=None):
    b = Brain(cfg or {"language": "en"}, now=NOW)
    b.start()
    return b


def brain_tests():
    b = brain()
    seq = [b.reply(x) for x in ("I want to book an appointment", "general consultation",
                                "tomorrow", "10 AM", "My name is Anita Rao", "9876543210")]
    d = b.reply("yes")
    check("brain EN full appointment", [r["state"] for r in seq] ==
          ["service", "date", "time", "name", "phone", "confirm"] and d["done"] and
          d["slots"] == {"name": "Anita Rao", "phone": "9876543210", "service": "General consultation",
                         "date": "2026-12-13", "time": "10:00", "intent": "appointment"}, d)

    b = brain({"language": "te"})
    r = b.reply("repu sayamtram 5 ki dental appointment kavali")
    b.reply("na peru Ramesh")
    c = b.reply("98765 43210")
    check("brain Roman Telugu one sentence + name/phone/yes",
          (r["slots"]["service"], r["slots"]["date"], r["slots"]["time"], r["state"]) ==
          ("Dental checkup", "2026-12-13", "17:00", "name") and c["state"] == "confirm"
          and b.reply("sare avunu")["done"], r)

    b = brain({"language": "te"})
    b.reply("రేపు అపాయింట్మెంట్ కావాలి")
    s = b.reply("పళ్లు")
    t = b.reply("సాయంత్రం ఐదు గంటలకు")
    n = b.reply("నా పేరు చరణ్")
    c = b.reply("తొమ్మిది ఎనిమిది ఏడు ఆరు ఐదు నాలుగు మూడు రెండు ఒకటి సున్నా")
    check("brain Telugu script + spoken Telugu phone",
          s["slots"]["service"] == "Dental checkup" and t["slots"]["time"] == "17:00"
          and n["slots"]["name"] == "చరణ్" and c["slots"]["phone"] == "9876543210"
          and b.reply("అవును")["done"], c)

    check("brain price/hours/location EN+Roman+Telugu",
          "₹300" in brain().reply("how much is a dental checkup?")["text"]
          and "9 AM to 9 PM" in brain().reply("eppudu open chestaru?")["text"]
          and "Hyderabad" in brain().reply("clinic ekkada undi?")["text"]
          and "₹600" in brain({"language": "te"}).reply("రక్త పరీక్ష ధర ఎంత?")["text"])
    b = brain()
    b.reply("human tho matladali, callback cheyandi")
    b.reply("na peru Priya")
    d = b.reply("9876543210")
    check("brain human callback", d["done"] and d["slots"]["intent"] == "callback" and d["qualified"], d)
    b = brain()
    check("brain unclear twice offers human",
          "did not understand" in b.reply("zzz qqq")["text"] and "human" in b.reply("blorp glorp")["text"])
    b = brain()
    b.reply("dental appointment tomorrow 5 pm"); b.reply("my name is Kiran"); b.reply("9876543210")
    r = b.reply("no")
    b.reply("monday")
    check("brain confirm no re-asks day, keeps phone",
          r["state"] == "date" and r["slots"]["phone"] == "9876543210"
          and b.reply("11 am")["state"] == "confirm" and b.reply("yes")["slots"]["date"] == "2026-12-14", r)
    b = brain({"language": "en", "goal": "lead"})
    r = b.reply("dental kavali"); b.reply("Suresh"); b.reply("9876543210")
    check("brain lead goal, no date/time", r["state"] == "name" and b.reply("ok")["done"])
    check("brain phones: +91/spoken EN/spoken Roman/reject short",
          extract_phone("+91 98765 43210") == "9876543210"
          and extract_phone("nine eight seven six five four three two one zero") == "9876543210"
          and extract_phone("tommidi enimidi edu aaru aidu nalugu moodu rendu okati sunya") == "9876543210"
          and extract_phone("98765") is None and extract_phone("1234567890") is None)
    check("brain dates/times fixed clock",
          extract_date("ellundi", NOW) == "2026-12-14" and extract_date("సోమవారం", NOW) == "2026-12-14"
          and extract_date("saturday", NOW) == "2026-12-19" and extract_date("20/12/2026", NOW) == "2026-12-20"
          and extract_time("5:30 pm") == "17:30" and extract_time("ఐదు గంటలకు") == "17:00"
          and extract_time("5") is None and extract_time("5", True) == "17:00")
    check("brain disclosure + fever is not a name",
          "AI assistant, not a human" in Brain({"language": "en"}).start()["text"]
          and "AI అసిస్టెంట్" in Brain({"language": "te"}).start()["text"]
          and brain().reply("I am having fever, appointment kavali")["slots"]["name"] is None)


# --------------------------------------------------------- HTTP tests
def main():
    brain_tests()
    tmp = tempfile.mkdtemp(prefix="calling-agent-test-")
    srv = make_server("127.0.0.1", 0, db_path=os.path.join(tmp, "test.db"))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % port
    TOKEN = {"X-Admin-Token": os.environ["ADMIN_TOKEN"]}

    def req(method, path, data=None, headers=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        r = urllib.request.Request(base + path, data=body, method=method,
                                   headers={"Content-Type": ctype, **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode()

    def j(method, path, data=None, headers=None):
        code, _, body = req(method, path, data, headers)
        return code, json.loads(body) if body else {}

    try:
        code, h = j("GET", "/api/health")
        check("health ok, auth on, live telephony false",
              code == 200 and h["ok"] and h["auth_required"] and h["live_telephony_tested"] is False, h)
        code, headers, html = req("GET", "/")
        check("frontend served at / with backend wiring + credit",
              code == 200 and "text/html" in headers["Content-Type"]
              and "designed by charan" in html and "/api/health" in html
              and 'location.protocol!=="http:"' in html)
        code, _ = j("GET", "/api/stats")
        code2, _ = j("GET", "/api/stats", headers={"X-Admin-Token": "wrong"})
        check("auth rejected: no token and wrong token = 401", code == 401 and code2 == 401)
        code, stats = j("GET", "/api/stats", headers=TOKEN)
        check("auth accepted, empty stats", code == 200 and stats["total_calls"] == 0, stats)

        code, agent = j("POST", "/api/agents", {"business_name": "Test Clinic", "language": "te"}, TOKEN)
        aid = agent.get("id")
        check("agents create (Telugu)", code == 201 and aid and agent["services"], agent)
        code, agent2 = j("POST", "/api/agents",
                         {"business_name": "Test Clinic & Co", "language": "en",
                          "services": "Dental checkup | ₹300 | dental, tooth\nGeneral | ₹500 | general"}, TOKEN)
        check("agents create (English, services text)", code == 201 and len(agent2["services"]) == 2, agent2)
        code, lst = j("GET", "/api/agents", headers=TOKEN)
        check("agents list", code == 200 and len(lst["agents"]) == 2)
        code, upd = j("PATCH", "/api/agents/%d" % aid, {"hours": "10 AM to 8 PM"}, TOKEN)
        check("agents update keeps other fields",
              code == 200 and upd["hours"] == "10 AM to 8 PM" and upd["business_name"] == "Test Clinic", upd)
        check("validation: bad language / missing business / bad services",
              j("POST", "/api/agents", {"business_name": "X", "language": "hi"}, TOKEN)[0] == 400
              and j("POST", "/api/agents", {"language": "te"}, TOKEN)[0] == 400
              and j("POST", "/api/agents", {"business_name": "X", "services": []}, TOKEN)[0] == 400)

        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        def converse(start_data, messages):
            code, r = j("POST", "/api/brain/start", start_data)
            assert code == 201, r
            sid, out = r["session_id"], [r]
            for msg in messages:
                code, r = j("POST", "/api/brain/reply", {"session_id": sid, "text": msg})
                assert code == 200, r
                out.append(r)
            return out

        out = converse({"agent_id": aid},
                       ["రేపు అపాయింట్మెంట్ కావాలి", "పళ్లు", "సాయంత్రం ఐదు గంటలకు", "నా పేరు చరణ్",
                        "తొమ్మిది ఎనిమిది ఏడు ఆరు ఐదు నాలుగు మూడు రెండు ఒకటి సున్నా", "అవును"])
        check("API brain full Telugu conversation saved",
              "AI అసిస్టెంట్" in out[0]["text"] and out[-1]["done"] and out[-1]["qualified"]
              and out[-1]["slots"]["date"] == tomorrow and out[-1]["slots"]["time"] == "17:00"
              and out[-1].get("call_id"), out[-1])
        out = converse({"config": {"businessName": "City Care", "language": "en"}},
                       ["I want to book an appointment", "dental", "tomorrow", "10 AM",
                        "My name is Anita Rao", "9876543211", "yes"])
        check("API brain full English conversation saved",
              out[-1]["done"] and out[-1]["slots"]["name"] == "Anita Rao" and out[-1].get("call_id"), out[-1])
        out = converse({"agent_id": aid},
                       ["prices entha?", "repu sayamtram 5 ki dental appointment kavali",
                        "na peru Ramesh", "9876543212", "sare avunu"])
        check("API brain Roman Telugu + price question",
              "₹500" in out[1]["text"] and out[-1]["done"] and out[-1]["slots"]["phone"] == "9876543212", out)
        check("brain unknown session = 404",
              j("POST", "/api/brain/reply", {"session_id": "nope", "text": "hi"})[0] == 404)

        code, call = j("POST", "/api/calls",
                       {"agent_id": aid, "source": "browser", "business": "Test Clinic", "language": "te",
                        "durationSec": 42, "startedAt": "2026-12-12T10:00:00+05:30",
                        "slots": {"name": "Kavya", "phone": "+91 98765 43213", "intent": "lead",
                                  "service": "Blood test", "date": None, "time": None},
                        "transcript": [{"who": "agent", "text": "Namaskaram"}, {"who": "user", "text": "=blood test kavali"}]})
        check("calls create, phone normalised, qualified computed",
              code == 201 and call["slots"]["phone"] == "9876543213" and call["qualified"], call)
        cid = call["id"]
        code, got = j("GET", "/api/calls/%d" % cid, headers=TOKEN)
        check("calls get with transcript", code == 200 and len(got["transcript"]) == 2, got)
        code, tr = j("POST", "/api/calls/%d/transcript" % cid,
                     {"transcript": [{"who": "system", "text": "follow up"}]}, TOKEN)
        code2, tr2 = j("GET", "/api/calls/%d/transcript" % cid, headers=TOKEN)
        check("transcripts append + list", code == 201 and code2 == 200 and len(tr2["transcript"]) == 3, tr)
        check("validation: bad phone/date/time/agent/source/JSON/404",
              j("POST", "/api/calls", {"slots": {"phone": "12345"}})[0] == 400
              and j("POST", "/api/calls", {"slots": {"date": "12-13-2026"}})[0] == 400
              and j("POST", "/api/calls", {"slots": {"time": "25:00"}})[0] == 400
              and j("POST", "/api/calls", {"agent_id": 9999})[0] == 400
              and j("POST", "/api/calls", {"source": "sim-box"})[0] == 400
              and req("POST", "/api/calls", raw=b"{not json")[0] == 400
              and j("GET", "/api/calls/9999", headers=TOKEN)[0] == 404
              and j("GET", "/nope")[0] == 404)
        code, headers, _ = req("GET", "/api/health", headers={"Origin": "http://localhost:3000"})
        _, headers2, _ = req("GET", "/api/health", headers={"Origin": "https://evil.example"})
        check("CORS local only", headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"
              and headers2.get("Access-Control-Allow-Origin") is None)

        # ---- simulated Plivo (no account, no real call) ----
        def plivo(path, **fields):
            data = urlencode({"CallUUID": "sim-1", "From": "919876543210",
                              "To": "918000000000", **fields}).encode()
            code, _, body = req("POST", path, raw=data, ctype="application/x-www-form-urlencoded")
            return code, body, ET.fromstring(body) if body else None

        code, body, root = plivo("/webhooks/plivo/answer?agent_id=%d" % agent2["id"])
        gi = root.find("GetInput")
        check("Plivo answer: AI + saved-answers disclosure, GetInput gather, XML escaped",
              code == 200 and "AI assistant, not a human" in body and "will be saved" in body
              and gi is not None and "/webhooks/plivo/gather" in gi.get("action")
              and "Test Clinic &amp; Co" in body, body)
        for speech in ("I want to book an appointment", "dental", "tomorrow", "5 pm",
                       "my name is Kiran"):
            code, body, root = plivo("/webhooks/plivo/gather", Speech=speech)
        code, body, root = plivo("/webhooks/plivo/gather", Speech="9876543214")
        check("Plivo gather walks brain to confirm (dtmf speech)",
              root.find("GetInput") is not None
              and root.find("GetInput").get("inputType") == "dtmf speech"
              and "Please confirm" in body, body)
        code, body, _ = plivo("/webhooks/plivo/gather", Digits="1")
        check("Plivo press 1 confirms and saves", "appointment request is saved" in body, body)
        code, calls = j("GET", "/api/calls", headers=TOKEN)
        plivo_calls = [c for c in calls["calls"] if c["source"] == "plivo"]
        check("Plivo lead in DB with transcript + caller",
              len(plivo_calls) == 1 and plivo_calls[0]["slots"]["phone"] == "9876543214"
              and plivo_calls[0]["qualified"] and len(plivo_calls[0]["transcript"]) >= 10
              and plivo_calls[0]["caller_number"] == "919876543210", plivo_calls)
        plivo("/webhooks/plivo/hangup")
        code, calls = j("GET", "/api/calls", headers=TOKEN)
        check("Plivo hangup after save does not duplicate",
              len([c for c in calls["calls"] if c["source"] == "plivo"]) == 1)
        # partial call: answer, one answer, hang up
        def plivo2(path, **f):
            data = urlencode({"CallUUID": "sim-2", "From": "919876543299", **f}).encode()
            return req("POST", path, raw=data, ctype="application/x-www-form-urlencoded")
        plivo2("/webhooks/plivo/answer?agent_id=%d" % agent2["id"])
        plivo2("/webhooks/plivo/gather", Speech="dental appointment tomorrow")
        code, _, body = plivo2("/webhooks/plivo/hangup")
        code2, calls = j("GET", "/api/calls", headers=TOKEN)
        partial = [c for c in calls["calls"] if c["status"] == "hung_up"]
        check("Plivo hangup saves partial call once", code == 200 and len(partial) == 1, partial)
        os.environ["WEBHOOK_SECRET"] = "test-webhook-secret"
        try:
            blocked = plivo2("/webhooks/plivo/answer")[0]
            data = urlencode({"CallUUID": "sim-3"}).encode()
            allowed = req("POST", "/webhooks/plivo/answer?k=test-webhook-secret", raw=data,
                          ctype="application/x-www-form-urlencoded")[0]
        finally:
            os.environ.pop("WEBHOOK_SECRET", None)
        check("Plivo webhook secret gate", blocked == 403 and allowed == 200)

        code, leads = j("GET", "/api/leads", headers=TOKEN)
        code2, stats = j("GET", "/api/dashboard/stats", headers=TOKEN)
        check("leads + dashboard stats",
              code == 200 and all(c["slots"]["phone"] for c in leads["leads"])
              and stats["total_calls"] == 6 and stats["leads"] == 5 and stats["qualified"] == 5
              and stats["agents"] == 2 and stats["by_source"].get("plivo") == 2, stats)
        code, headers, csv_body = req("GET", "/api/export.csv", headers=TOKEN)
        check("CSV export: header, leads, formula-safe",
              code == 200 and "text/csv" in headers["Content-Type"]
              and "started_at" in csv_body and "9876543214" in csv_body
              and "చరణ్" in csv_body and ",=blood" not in csv_body)
        check("CSV needs admin token", req("GET", "/api/export.csv")[0] == 401)

        token = os.environ.pop("ADMIN_TOKEN")
        try:
            code, h = j("GET", "/api/health")
            dev = j("GET", "/api/stats")[0]
        finally:
            os.environ["ADMIN_TOKEN"] = token
        check("dev mode when ADMIN_TOKEN unset (flagged in health)",
              h["dev_mode"] is True and dev == 200)
    finally:
        srv.shutdown()
        srv.server_close()
    passed = sum(ok for _, ok in CHECKS)
    print("\n%d/%d local checks passed. Plivo was SIMULATED: no account, "
          "no real call, not live-tested." % (passed, len(CHECKS)))
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
