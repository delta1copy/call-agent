#!/usr/bin/env python3
"""Calling-agent backend: Python standard library only (no pip installs).

SQLite + REST API + server-side Telugu/English/Roman Telugu rule brain
(brain.py, same logic as ../index.html) + inbound Plivo webhook shape.
Serves ../index.html at / so the browser demo and backend are one address.

STATUS, HONESTLY: locally tested only (test_backend.py). Not deployed.
No Plivo account, no phone number, no real call has ever passed through
this file. Live calls still need a Plivo account with India KYC, a rented
number and a public HTTPS address. No outbound dialling code, no SIM use,
no fake calls, no network calls out, no credentials in code.

Environment variables (secrets come from here only, never from code)
---------------------------------------------------------------------
  HOST              default 127.0.0.1        PORT   default 8765
  CALLING_AGENT_DB  default ./calling_agent.db (next to this file)
  ADMIN_TOKEN       if set, dashboard APIs need header X-Admin-Token.
                    If unset: LOCAL DEV MODE, dashboard APIs are open --
                    a warning is printed. Always set it before exposing
                    this server beyond your own laptop.
  PUBLIC_BASE_URL   e.g. https://calls.example.in (required live for
                    Plivo action URLs; derived from Host for local tests)
  WEBHOOK_SECRET    optional shared token for Plivo webhooks (?k=... or
                    X-Webhook-Secret header). A basic gate only.
  PLIVO_AUTH_TOKEN  reserved for real Plivo signature validation.
  ASR_LANGUAGE      Plivo GetInput language override (verify support!)
  DEFAULT_AGENT_ID  agent used for Plivo calls (else first agent, else
                    built-in sample config)
  BUSINESS_NAME / AGENT_LANGUAGE   sample-config overrides for Plivo

TODO BEFORE ANY LIVE PLIVO USE (do not skip):
  * Implement Plivo's current webhook signature validation exactly as
    Plivo documents it at that time (HMAC over the request URL/nonce with
    PLIVO_AUTH_TOKEN). It is deliberately NOT guessed here: a wrong
    signature check that looks secure is worse than this clear TODO plus
    the WEBHOOK_SECRET gate. Verify with a real Plivo test call.
  * Verify Plivo ASR (<GetInput>) and <Speak> language/voice support for
    te-IN / en-IN, no-input behaviour, and pricing (Plivo ASR was priced
    far above the phone line in our plan -- see ../telephony/README.md).
  * Serve over HTTPS, set ADMIN_TOKEN + WEBHOOK_SECRET, back up the DB.
  * Caller numbers/transcripts are personal data (DPDP): keep only what
    the business needs, protect the DB file, delete on request.
  * INBOUND ONLY. Promotional AI calls in India need a 140-series number,
    DLT, consent and DND scrubbing. Never cold-call with this.

Run:  python server.py        (Windows: double-click start.bat)
designed by charan
"""
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import uuid
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from brain import Brain, default_config, extract_phone, is_qualified, parse_services  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_HTML = os.path.join(os.path.dirname(HERE), "index.html")
MAX_BODY = 262144


def env(name, default=""):
    return os.environ.get(name, default).strip()


def now_utc():
    return datetime.now(timezone.utc).isoformat()


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------------ store
SCHEMA = """
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY AUTOINCREMENT, business_name TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'te', goal TEXT NOT NULL DEFAULT 'appointment',
  greeting TEXT NOT NULL DEFAULT '', hours TEXT NOT NULL DEFAULT '',
  location TEXT NOT NULL DEFAULT '', services_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER REFERENCES agents(id), source TEXT NOT NULL DEFAULT 'browser',
  external_id TEXT UNIQUE, caller_number TEXT, business TEXT, language TEXT,
  goal TEXT, started_at TEXT NOT NULL, ended_at TEXT, duration_sec INTEGER DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'finished', name TEXT, phone TEXT, intent TEXT,
  service TEXT, date TEXT, time TEXT, qualified INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transcripts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  call_id INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
  who TEXT NOT NULL, text TEXT NOT NULL, at TEXT);
CREATE TABLE IF NOT EXISTS brain_sessions(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, agent_id INTEGER,
  config_json TEXT NOT NULL, state_json TEXT NOT NULL,
  transcript_json TEXT NOT NULL DEFAULT '[]', meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
"""
# Leads are calls with a phone number (one source of truth, no drift).


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as c:
            c.executescript(SCHEMA)

    def db(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        return c


# -------------------------------------------------------------- validation
def _str(data, key, limit, required=False, default=None):
    v = data.get(key, default)
    if v is None or v == "":
        if required:
            raise ApiError(400, "%s is required" % key)
        return v
    if not isinstance(v, str):
        raise ApiError(400, "%s must be a string" % key)
    v = v.strip()
    if len(v) > limit:
        raise ApiError(400, "%s is too long (max %d)" % (key, limit))
    if required and not v:
        raise ApiError(400, "%s is required" % key)
    return v


def _services(value):
    if isinstance(value, str):
        value = parse_services(value)
    if not isinstance(value, list) or not 1 <= len(value) <= 30:
        raise ApiError(400, "services must be a list of 1 to 30 services")
    out = []
    for s in value:
        if not isinstance(s, dict):
            raise ApiError(400, "each service must be an object")
        kw = s.get("keywords") or []
        if isinstance(kw, str):
            kw = [x.strip() for x in kw.split(",") if x.strip()]
        if not isinstance(kw, list) or len(kw) > 50 or not all(isinstance(x, str) and len(x) <= 80 for x in kw):
            raise ApiError(400, "service keywords must be short strings")
        out.append({"name": _str(s, "name", 120, required=True),
                    "price": _str(s, "price", 50, default="") or "",
                    "keywords": [x.lower() for x in kw]})
    return out


def validate_config(data, base=None):
    """Accept camelCase (browser) or snake_case (API); return camelCase."""
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    d = dict(data)
    if "businessName" not in d:
        for k in ("business_name", "business", "name"):
            if k in d:
                d["businessName"] = d[k]
                break
    cfg = {**(base or default_config())}
    if "businessName" in d:
        cfg["businessName"] = _str(d, "businessName", 120, required=True)
    elif base is None and data.get("_require_business"):
        raise ApiError(400, "business_name is required")
    if "language" in d:
        if d["language"] not in ("te", "en"):
            raise ApiError(400, "language must be 'te' or 'en'")
        cfg["language"] = d["language"]
    if "goal" in d:
        if d["goal"] not in ("appointment", "lead"):
            raise ApiError(400, "goal must be 'appointment' or 'lead'")
        cfg["goal"] = d["goal"]
    for k, lim in (("greeting", 500), ("hours", 500), ("location", 500)):
        if k in d:
            cfg[k] = _str(d, k, lim, default="") or ""
    if "services" in d:
        cfg["services"] = _services(d["services"])
    return cfg


def validate_transcript(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 300:
        raise ApiError(400, "transcript must be a list of at most 300 messages")
    out = []
    for m in value:
        if not isinstance(m, dict):
            raise ApiError(400, "transcript messages must be objects")
        who = m.get("who", "user")
        who = {"caller": "user", "customer": "user"}.get(who, who)
        if who not in ("agent", "user", "system"):
            raise ApiError(400, "transcript who must be agent, user or system")
        out.append({"who": who, "text": _str(m, "text", 2000, required=True),
                    "at": _str(m, "at", 64)})
    return out


def validate_call(data, store):
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    slots = data.get("slots") or {}
    if not isinstance(slots, dict):
        raise ApiError(400, "slots must be an object")
    slots = {**slots, **{k: data[k] for k in ("name", "phone", "intent", "service", "date", "time")
                          if k in data and k not in slots}}
    agent_id = data.get("agent_id", data.get("agentId"))
    if agent_id is not None:
        if not isinstance(agent_id, int) or isinstance(agent_id, bool):
            raise ApiError(400, "agent_id must be an integer")
        with store.db() as c:
            if not c.execute("SELECT 1 FROM agents WHERE id=?", (agent_id,)).fetchone():
                raise ApiError(400, "agent_id does not exist")
    source = data.get("source", "browser")
    if source not in ("browser", "api", "plivo"):
        raise ApiError(400, "source must be browser, api or plivo")
    language = data.get("language")
    if language is not None and language not in ("te", "en"):
        raise ApiError(400, "language must be 'te' or 'en'")
    goal = data.get("goal")
    if goal is not None and goal not in ("appointment", "lead"):
        raise ApiError(400, "goal must be 'appointment' or 'lead'")
    intent = slots.get("intent")
    if intent is not None and intent not in ("appointment", "lead", "callback"):
        raise ApiError(400, "intent must be appointment, lead or callback")
    phone = slots.get("phone")
    if phone:
        if not isinstance(phone, str):
            raise ApiError(400, "phone must be a string")
        phone = extract_phone(phone)
        if not phone:
            raise ApiError(400, "phone must be a valid 10-digit Indian mobile number")
    d = _str(slots, "date", 10)
    if d:
        try:
            date.fromisoformat(d)
        except ValueError:
            raise ApiError(400, "date must be YYYY-MM-DD")
    t = _str(slots, "time", 5)
    if t and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
        raise ApiError(400, "time must be HH:MM (24 hour)")
    dur = data.get("duration_sec", data.get("durationSec", 0))
    if not isinstance(dur, (int, float)) or isinstance(dur, bool) or not 0 <= dur <= 86400:
        raise ApiError(400, "duration_sec must be a number from 0 to 86400")
    clean = {"name": _str(slots, "name", 120), "phone": phone or None, "intent": intent,
             "service": _str(slots, "service", 120), "date": d, "time": t}
    return {
        "agent_id": agent_id, "source": source,
        "external_id": _str(data, "external_id", 128),
        "caller_number": _str(data, "caller_number", 32),
        "business": _str(data, "business", 120), "language": language, "goal": goal,
        "started_at": _str(data, "started_at", 64) or _str(data, "startedAt", 64) or now_utc(),
        "ended_at": _str(data, "ended_at", 64), "duration_sec": int(dur),
        "status": _str(data, "status", 32) or "finished",
        **clean, "qualified": 1 if is_qualified(clean) else 0,
        "transcript": validate_transcript(data.get("transcript")),
    }


# ------------------------------------------------------------------- rows
def agent_row(r):
    return {"id": r["id"], "business_name": r["business_name"], "businessName": r["business_name"],
            "language": r["language"], "goal": r["goal"], "greeting": r["greeting"],
            "hours": r["hours"], "location": r["location"],
            "services": json.loads(r["services_json"]),
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def agent_config(r):
    a = agent_row(r)
    return {k: a[k] for k in ("businessName", "language", "goal", "greeting", "hours", "location", "services")}


def call_row(store, r, with_transcript=True):
    out = {"id": r["id"], "agent_id": r["agent_id"], "source": r["source"],
           "external_id": r["external_id"], "caller_number": r["caller_number"],
           "business": r["business"], "language": r["language"], "goal": r["goal"],
           "started_at": r["started_at"], "startedAt": r["started_at"],
           "ended_at": r["ended_at"], "duration_sec": r["duration_sec"],
           "durationSec": r["duration_sec"], "status": r["status"],
           "slots": {k: r[k] for k in ("name", "phone", "intent", "service", "date", "time")},
           "qualified": bool(r["qualified"]), "created_at": r["created_at"]}
    if with_transcript:
        with store.db() as c:
            out["transcript"] = [dict(x) for x in c.execute(
                "SELECT who,text,at FROM transcripts WHERE call_id=? ORDER BY id", (r["id"],))]
    return out


def insert_call(store, v):
    cols = ["agent_id", "source", "external_id", "caller_number", "business", "language",
            "goal", "started_at", "ended_at", "duration_sec", "status", "name", "phone",
            "intent", "service", "date", "time", "qualified"]
    with store.db() as c:
        cur = c.execute("INSERT INTO calls(%s,created_at) VALUES(%s,?)" %
                        (",".join(cols), ",".join("?" * len(cols))),
                        [v[k] for k in cols] + [now_utc()])
        cid = cur.lastrowid
        c.executemany("INSERT INTO transcripts(call_id,who,text,at) VALUES(?,?,?,?)",
                      [(cid, m["who"], m["text"], m.get("at")) for m in v["transcript"]])
        row = c.execute("SELECT * FROM calls WHERE id=?", (cid,)).fetchone()
    return call_row(store, row)


# -------------------------------------------------------------------- app
class App:
    def __init__(self, db_path=None):
        self.store = Store(db_path or env("CALLING_AGENT_DB") or os.path.join(HERE, "calling_agent.db"))

    # sessions ------------------------------------------------------
    def save_session(self, sid, kind, agent_id, brain, transcript, meta):
        with self.store.db() as c:
            c.execute("""INSERT INTO brain_sessions(id,kind,agent_id,config_json,state_json,
                           transcript_json,meta_json,created_at,updated_at)
                         VALUES(?,?,?,?,?,?,?,?,?)
                         ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json,
                           transcript_json=excluded.transcript_json,
                           meta_json=excluded.meta_json, updated_at=excluded.updated_at""",
                      (sid, kind, agent_id, json.dumps(brain.cfg, ensure_ascii=False),
                       json.dumps(brain.to_dict(), ensure_ascii=False),
                       json.dumps(transcript, ensure_ascii=False),
                       json.dumps(meta, ensure_ascii=False), now_utc(), now_utc()))

    def load_session(self, sid):
        with self.store.db() as c:
            r = c.execute("SELECT * FROM brain_sessions WHERE id=?", (sid,)).fetchone()
        if not r:
            return None
        brain = Brain.from_dict(json.loads(r["config_json"]), json.loads(r["state_json"]))
        return {"row": r, "brain": brain, "transcript": json.loads(r["transcript_json"]),
                "meta": json.loads(r["meta_json"]), "agent_id": r["agent_id"], "kind": r["kind"]}

    def config_for(self, data):
        agent_id = data.get("agent_id", data.get("agentId"))
        if agent_id is not None:
            if not isinstance(agent_id, int) or isinstance(agent_id, bool):
                raise ApiError(400, "agent_id must be an integer")
            with self.store.db() as c:
                r = c.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
            if not r:
                raise ApiError(404, "agent not found")
            return agent_id, agent_config(r)
        cfg_data = data.get("config") if isinstance(data.get("config"), dict) else data
        return None, validate_config(cfg_data)


# ------------------------------------------------------------------ Plivo
def _xml(inner):
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>%s</Response>' % inner).encode()


def _speak(text):
    return "<Speak>%s</Speak>" % escape(str(text))


def _attr(v):
    return escape(str(v), {'"': "&quot;"})


def plivo_ask(base, sid, prompt, language, confirm=False, prefix=""):
    action = "%s/webhooks/plivo/gather?sid=%s" % (base, quote(sid))
    if env("WEBHOOK_SECRET"):
        action += "&k=" + quote(env("WEBHOOK_SECRET"))
    asr = env("ASR_LANGUAGE") or ("te-IN" if language == "te" else "en-IN")
    inner = (prefix +
             '<GetInput action="%s" method="POST" inputType="%s" language="%s" '
             'executionTimeout="15" speechEndTimeout="auto" numDigits="%s" finishOnKey="#">%s</GetInput>'
             % (_attr(action), "dtmf speech" if confirm else "speech", _attr(asr),
                "1" if confirm else "15", _speak(prompt))
             + _speak("Sorry, I did not hear anything. Please call again. Goodbye."
                      if language == "en" else
                      "క్షమించండి, నాకు ఏమీ వినిపించలేదు. దయచేసి మళ్ళీ కాల్ చేయండి."))
    return _xml(inner)


NOTICE = {"en": "Please note: your answers will be saved so the team can help you. "
                "If you do not agree, please hang up now.",
          "te": "గమనిక: టీమ్ మీకు సహాయం చేయడానికి మీ సమాధానాలు సేవ్ అవుతాయి. "
                "మీకు ఇష్టం లేకపోతే, దయచేసి ఇప్పుడే కాల్ కట్ చేయండి."}


# ---------------------------------------------------------------- handler
class Handler(BaseHTTPRequestHandler):
    server_version = "CallingAgent/1.0"

    def log_message(self, fmt, *args):
        # Path only: query strings can carry ?k=WEBHOOK_SECRET; caller
        # numbers and transcripts never belong in logs.
        sys.stderr.write("%s %s\n" % (self.command, urlparse(self.path).path))

    @property
    def app(self):
        return self.server.app

    # plumbing ------------------------------------------------------
    def _cors_origin(self):
        o = self.headers.get("Origin", "")
        return o if re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", o) else None

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self._cors_origin()
        if origin:  # CORS: local origins only, never *
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, OPTIONS")
            self.send_header("Vary", "Origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ApiError(413, "request body too large")
        return self.rfile.read(n) if n else b""

    def _json(self):
        raw = self._body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "invalid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "JSON object expected")
        return data

    def _require_admin(self):
        token = env("ADMIN_TOKEN")
        if not token:
            return  # local dev mode (warning printed at startup)
        given = self.headers.get("X-Admin-Token", "")
        if not given and self.headers.get("Authorization", "").startswith("Bearer "):
            given = self.headers["Authorization"][7:]
        if not secrets.compare_digest(given, token):
            raise ApiError(401, "admin token required (X-Admin-Token header)")

    def _limit(self, q):
        try:
            n = int(q.get("limit", ["200"])[0])
        except ValueError:
            raise ApiError(400, "limit must be an integer")
        if not 1 <= n <= 500:
            raise ApiError(400, "limit must be 1 to 500")
        return n

    # routing -------------------------------------------------------
    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_PATCH(self):
        self._route("PATCH")

    def _route(self, method):
        url = urlparse(self.path)
        path, q = url.path.rstrip("/") or "/", parse_qs(url.query)
        try:
            self._dispatch(method, path, q)
        except ApiError as e:
            self._send(e.status, {"error": e.message})
        except sqlite3.IntegrityError:
            self._send(409, {"error": "duplicate record (external_id already saved)"})
        except BrokenPipeError:
            pass
        except Exception:  # never leak a stack trace or personal data
            import traceback
            traceback.print_exc()
            self._send(500, {"error": "internal error"})

    def _dispatch(self, method, path, q):
        store = self.app.store
        if method == "GET" and path in ("/", "/index.html"):
            with open(INDEX_HTML, "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if method == "GET" and path == "/api/health":
            return self._send(200, {"ok": True, "service": "calling-agent-backend",
                                    "database": "sqlite", "auth_required": bool(env("ADMIN_TOKEN")),
                                    "dev_mode": not env("ADMIN_TOKEN"),
                                    "live_telephony_tested": False})

        # agents (dashboard: admin)
        if path == "/api/agents" and method == "POST":
            self._require_admin()
            data = self._json()
            data["_require_business"] = True
            cfg = validate_config(data)
            with store.db() as c:
                cur = c.execute("""INSERT INTO agents(business_name,language,goal,greeting,hours,
                                     location,services_json,created_at,updated_at)
                                   VALUES(?,?,?,?,?,?,?,?,?)""",
                                (cfg["businessName"], cfg["language"], cfg["goal"], cfg["greeting"],
                                 cfg["hours"], cfg["location"],
                                 json.dumps(cfg["services"], ensure_ascii=False), now_utc(), now_utc()))
                row = c.execute("SELECT * FROM agents WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._send(201, agent_row(row))
        if path == "/api/agents" and method == "GET":
            self._require_admin()
            with store.db() as c:
                rows = c.execute("SELECT * FROM agents ORDER BY id").fetchall()
            return self._send(200, {"agents": [agent_row(r) for r in rows]})
        m = re.fullmatch(r"/api/agents/(\d+)", path)
        if m and method in ("GET", "PUT", "PATCH"):
            self._require_admin()
            aid = int(m.group(1))
            with store.db() as c:
                row = c.execute("SELECT * FROM agents WHERE id=?", (aid,)).fetchone()
                if not row:
                    raise ApiError(404, "agent not found")
                if method != "GET":
                    cfg = validate_config(self._json(), base=agent_config(row))
                    c.execute("""UPDATE agents SET business_name=?,language=?,goal=?,greeting=?,
                                   hours=?,location=?,services_json=?,updated_at=? WHERE id=?""",
                              (cfg["businessName"], cfg["language"], cfg["goal"], cfg["greeting"],
                               cfg["hours"], cfg["location"],
                               json.dumps(cfg["services"], ensure_ascii=False), now_utc(), aid))
                    row = c.execute("SELECT * FROM agents WHERE id=?", (aid,)).fetchone()
            return self._send(200, agent_row(row))

        # brain (public: this is the caller-facing conversation)
        if path == "/api/brain/start" and method == "POST":
            data = self._json()
            agent_id, cfg = self.app.config_for(data)
            brain, sid = Brain(cfg), uuid.uuid4().hex
            r = brain.start()
            self.app.save_session(sid, "api", agent_id, brain,
                                  [{"who": "agent", "text": r["text"], "at": now_utc()}],
                                  {"started_at": now_utc()})
            return self._send(201, {"session_id": sid, "agent_id": agent_id, **r})
        if path == "/api/brain/reply" and method == "POST":
            data = self._json()
            sid = _str(data, "session_id", 128, required=True)
            text = data.get("text", data.get("message", ""))
            if not isinstance(text, str) or len(text) > 2000:
                raise ApiError(400, "text must be a string of at most 2000 characters")
            s = self.app.load_session(sid)
            if not s:
                raise ApiError(404, "brain session not found (start a new one)")
            r = s["brain"].reply(text)
            transcript = s["transcript"] + [{"who": "user", "text": text, "at": now_utc()},
                                            {"who": "agent", "text": r["text"], "at": now_utc()}]
            self.app.save_session(sid, s["kind"], s["agent_id"], s["brain"], transcript, s["meta"])
            out = {"session_id": sid, **r}
            if r["done"] and data.get("save_call", True) and not s["meta"].get("call_id"):
                call = self._save_session_call(sid, s, transcript, "api")
                out["call_id"] = call["id"] if call else None
            return self._send(200, out)

        # calls
        if path == "/api/calls" and method == "POST":
            return self._send(201, insert_call(store, validate_call(self._json(), store)))
        if path in ("/api/calls", "/api/leads") and method == "GET":
            self._require_admin()
            where = "WHERE phone IS NOT NULL" if path == "/api/leads" else ""
            with store.db() as c:
                rows = c.execute("SELECT * FROM calls %s ORDER BY id DESC LIMIT ?" % where,
                                 (self._limit(q),)).fetchall()
            key = "leads" if path == "/api/leads" else "calls"
            return self._send(200, {key: [call_row(store, r) for r in rows]})
        m = re.fullmatch(r"/api/calls/(\d+)(/transcript)?", path)
        if m:
            self._require_admin()
            cid = int(m.group(1))
            with store.db() as c:
                row = c.execute("SELECT * FROM calls WHERE id=?", (cid,)).fetchone()
            if not row:
                raise ApiError(404, "call not found")
            if m.group(2) and method == "GET":
                return self._send(200, {"call_id": cid,
                                        "transcript": call_row(store, row)["transcript"]})
            if m.group(2) and method == "POST":
                msgs = validate_transcript(self._json().get("transcript"))
                if not msgs:
                    raise ApiError(400, "transcript is required")
                with store.db() as c:
                    c.executemany("INSERT INTO transcripts(call_id,who,text,at) VALUES(?,?,?,?)",
                                  [(cid, x["who"], x["text"], x.get("at")) for x in msgs])
                return self._send(201, {"call_id": cid, "added": len(msgs),
                                        "transcript": call_row(store, row)["transcript"]})
            if method == "GET" and not m.group(2):
                return self._send(200, call_row(store, row))

        if path in ("/api/stats", "/api/dashboard/stats") and method == "GET":
            self._require_admin()
            with store.db() as c:
                one = lambda sql, *a: c.execute(sql, a).fetchone()[0]  # noqa: E731
                stats = {
                    "total_calls": one("SELECT COUNT(*) FROM calls"),
                    "leads": one("SELECT COUNT(*) FROM calls WHERE phone IS NOT NULL"),
                    "qualified": one("SELECT COUNT(*) FROM calls WHERE qualified=1"),
                    "agents": one("SELECT COUNT(*) FROM agents"),
                    "calls_today_utc": one("SELECT COUNT(*) FROM calls WHERE substr(started_at,1,10)=?",
                                           datetime.now(timezone.utc).date().isoformat()),
                    "by_intent": {r[0] or "none": r[1] for r in
                                  c.execute("SELECT intent,COUNT(*) FROM calls GROUP BY intent")},
                    "by_source": {r[0]: r[1] for r in
                                  c.execute("SELECT source,COUNT(*) FROM calls GROUP BY source")},
                }
            return self._send(200, stats)

        if path in ("/api/export.csv", "/api/calls.csv", "/api/leads.csv") and method == "GET":
            self._require_admin()
            with store.db() as c:
                rows = c.execute("SELECT * FROM calls ORDER BY id DESC LIMIT ?",
                                 (self._limit(q) if "limit" in q else 500,)).fetchall()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "started_at", "duration_sec", "source", "language", "business",
                        "name", "phone", "intent", "service", "date", "time", "qualified", "transcript"])

            def safe(v):  # stop spreadsheet formula injection from caller text
                v = "" if v is None else str(v)
                return "'" + v if v[:1] in ("=", "+", "-", "@") else v
            for r in rows:
                call = call_row(store, r)
                s = call["slots"]
                w.writerow([safe(x) for x in
                            [r["id"], r["started_at"], r["duration_sec"], r["source"], r["language"],
                             r["business"], s["name"], s["phone"], s["intent"], s["service"],
                             s["date"], s["time"], "yes" if r["qualified"] else "no",
                             " | ".join("%s: %s" % (x["who"], x["text"]) for x in call["transcript"])]])
            return self._send(200, ("﻿" + buf.getvalue()).encode(),
                              "text/csv; charset=utf-8",
                              {"Content-Disposition": 'attachment; filename="calling-agent-leads.csv"'})

        if method == "POST" and (path.startswith("/webhooks/plivo/") or
                                 path in ("/answer", "/gather", "/hangup")):
            return self._plivo(path.rsplit("/", 1)[-1], q)

        raise ApiError(404, "not found")

    # session -> saved call -----------------------------------------
    def _save_session_call(self, sid, s, transcript, source, status="finished"):
        brain, meta = s["brain"], s["meta"]
        if meta.get("call_id"):
            return None
        data = {"agent_id": s["agent_id"], "source": source, "status": status,
                "external_id": meta.get("external_id"), "caller_number": meta.get("caller_number"),
                "business": brain.cfg["businessName"], "language": brain.cfg["language"],
                "goal": brain.cfg["goal"], "started_at": meta.get("started_at"),
                "ended_at": now_utc(), "slots": brain.slots, "transcript": transcript}
        try:
            call = insert_call(self.app.store, validate_call(data, self.app.store))
        except sqlite3.IntegrityError:
            return None  # duplicate webhook: already saved
        meta["call_id"] = call["id"]
        self.app.save_session(sid, s["kind"], s["agent_id"], brain, transcript, meta)
        return call

    # Plivo inbound (UNTESTED LIVE) ----------------------------------
    def _plivo(self, action, q):
        secret = env("WEBHOOK_SECRET")
        given = q.get("k", [""])[0] or self.headers.get("X-Webhook-Secret", "")
        if secret and not secrets.compare_digest(given, secret):
            return self._send(403, b"forbidden", "text/plain")
        # TODO live: Plivo signature validation (see file header).
        params = {k: v[0] for k, v in
                  parse_qs(self._body().decode("utf-8", "replace")).items()}
        base = env("PUBLIC_BASE_URL").rstrip("/") or ("http://" + self.headers.get("Host", "localhost"))
        xml = "text/xml; charset=utf-8"
        call_uuid = (params.get("CallUUID") or "")[:128]
        sid = q.get("sid", [""])[0] or ("plivo-" + call_uuid if call_uuid else "")

        if action == "answer":
            if not call_uuid:
                call_uuid = uuid.uuid4().hex
                sid = "plivo-" + call_uuid
            existing = self.app.load_session(sid)
            if existing:  # duplicate answer webhook: repeat, don't reset
                b = existing["brain"]
                return self._send(200, plivo_ask(base, sid, b.last, b.cfg["language"],
                                                 b.state == "confirm"), xml)
            agent_id, cfg = self._plivo_config(q)
            brain = Brain(cfg)
            r = brain.start()
            meta = {"started_at": now_utc(), "external_id": "plivo:" + call_uuid,
                    "caller_number": (params.get("From") or "")[:32],
                    "to": (params.get("To") or "")[:32], "empty": 0}
            self.app.save_session(sid, "plivo", agent_id, brain,
                                  [{"who": "agent", "text": r["text"], "at": now_utc()}], meta)
            return self._send(200, plivo_ask(base, sid, r["text"], cfg["language"],
                                             prefix=_speak(NOTICE[cfg["language"]])), xml)

        s = self.app.load_session(sid) if sid else None
        if action == "hangup":
            if s and not s["meta"].get("call_id") and len(s["transcript"]) > 1:
                self._save_session_call(sid, s, s["transcript"], "plivo", status="hung_up")
            return self._send(200, _xml(""), xml)
        if action != "gather" or not s:
            return self._send(200, _xml(_speak("Sorry, something went wrong. Please call again.")), xml)

        brain, meta = s["brain"], s["meta"]
        speech = (params.get("Speech") or "").strip()[:2000]
        digits = re.sub(r"\D", "", params.get("Digits") or "")[:15]
        text = speech
        if not text and digits:
            text = {"1": "yes", "2": "no"}.get(digits, digits) if brain.state == "confirm" else digits
        if not text:
            meta["empty"] = int(meta.get("empty", 0)) + 1
            self.app.save_session(sid, "plivo", s["agent_id"], brain, s["transcript"], meta)
            if meta["empty"] > 2:
                if len(s["transcript"]) > 1:
                    self._save_session_call(sid, s, s["transcript"], "plivo", status="no_input")
                return self._send(200, _xml(_speak(
                    "Sorry, I could not hear you. Please call again. Goodbye."
                    if brain.cfg["language"] == "en" else
                    "క్షమించండి, నాకు వినిపించలేదు. దయచేసి మళ్ళీ కాల్ చేయండి.")), xml)
            return self._send(200, plivo_ask(base, sid, brain.last, brain.cfg["language"],
                                             brain.state == "confirm"), xml)
        meta["empty"] = 0
        r = brain.reply(text)
        transcript = s["transcript"] + [{"who": "user", "text": text, "at": now_utc()},
                                        {"who": "agent", "text": r["text"], "at": now_utc()}]
        self.app.save_session(sid, "plivo", s["agent_id"], brain, transcript, meta)
        if r["done"]:
            self._save_session_call(sid, {**s, "meta": meta}, transcript, "plivo")
            return self._send(200, _xml(_speak(r["text"])), xml)
        return self._send(200, plivo_ask(base, sid, r["text"], brain.cfg["language"],
                                         r["state"] == "confirm"), xml)

    def _plivo_config(self, q):
        wanted = q.get("agent_id", [""])[0] or env("DEFAULT_AGENT_ID")
        with self.app.store.db() as c:
            row = None
            if wanted.isdigit():
                row = c.execute("SELECT * FROM agents WHERE id=?", (int(wanted),)).fetchone()
            if row is None:
                row = c.execute("SELECT * FROM agents ORDER BY id LIMIT 1").fetchone()
        if row:
            return row["id"], agent_config(row)
        cfg = default_config()
        cfg["language"] = env("AGENT_LANGUAGE", "en") if env("AGENT_LANGUAGE", "en") in ("te", "en") else "en"
        if env("BUSINESS_NAME"):
            cfg["businessName"] = env("BUSINESS_NAME")[:120]
        return None, cfg


def make_server(host="127.0.0.1", port=8765, db_path=None):
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    srv.app = App(db_path)
    return srv


def main():
    host, port = env("HOST", "127.0.0.1"), int(env("PORT", "8765"))
    srv = make_server(host, port)
    print("Calling agent backend: http://%s:%d   (Ctrl+C to stop)" % (host, port))
    print("Database: %s" % srv.app.store.path)
    if not env("ADMIN_TOKEN"):
        print("WARNING: ADMIN_TOKEN is not set -- LOCAL DEV MODE, dashboard APIs are "
              "open on this machine. Set ADMIN_TOKEN before exposing this server anywhere.")
    print("Live phone calls are NOT enabled by this alone: Plivo KYC + number + "
          "public HTTPS are still needed. designed by charan")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
