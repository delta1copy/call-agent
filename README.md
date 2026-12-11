# Call Agent

A Telugu + English AI calling agent for small businesses — a live browser
voice agent, a full local backend, and a telephony adapter ready for a real
phone number. No API key, no pip installs, no paid services to run it.

![Call agent dashboard](screenshot.png)

## What it does

- **Talks live in the browser** — microphone in, agent voice out, using the
  free Web Speech API (`te-IN` / `en-IN`), with barge-in, mute, call timer,
  live transcript and a typed fallback.
- **Understands Telugu script, Roman Telugu and English** — name, Indian
  phone numbers (including spoken digits), dates like "repu" (tomorrow),
  times, services, prices, hours, location, yes/no, unclear answers and
  human-callback requests.
- **Business setup in the page** — business name, language, greeting,
  services, prices, hours, location, and goal (appointment or lead).
- **Dashboard** — calls, leads, qualified leads, transcripts and CSV export.
- **Honest by design** — the agent discloses it is an AI assistant, and a
  saved lead is a request, never a confirmed booking.

## Backend

`backend/` is Python standard library only (`http.server` + `sqlite3`):

- REST API: agents, calls, leads, transcripts, dashboard stats, CSV export,
  health, and a server-side conversation brain with sessions in SQLite.
- Inbound Plivo webhooks (answer / gather / hangup) with AI disclosure and
  lead saving. Secrets come from environment variables only.
- Admin-token auth for dashboard APIs, localhost-only CORS, input validation.
- The frontend uses the backend when it is running and falls back to
  `localStorage` otherwise, so `index.html` also works by double-click.

## How to run

1. Double-click `backend/start.bat` (Windows), or run `python backend/server.py`.
2. Open `http://127.0.0.1:8765` in Chrome.
3. Edit the business details, press **Start call**, allow the microphone,
   and talk — for example: "repu sayamtram 5 ki dental appointment kavali".
4. End the call; the lead appears in the dashboard and is saved in SQLite.

Chrome speech recognition needs internet. Telugu voice quality depends on
the voices installed on the device.

## Tests (2026-12-12)

- `python backend/test_backend.py` — **40/40 pass**: agents CRUD, full
  Telugu / English / Roman Telugu conversations, calls, leads, transcripts,
  stats, CSV, auth, validation, simulated Plivo webhooks.
- Headless Chromium — **7/7 pass**: typed Roman Telugu call saved to the
  database, reload from backend, offline `file://` mode, 0 page errors.
- `node test_brain.js` — all brain cases pass (one obsolete "no network
  code" check now fails because the page talks to its own local backend).

## Honest limit — live phone calls

The browser agent and backend really work today, free. **Real phone-number
calls are not enabled**: a real Indian number needs a licensed telecom
account (for example Plivo), KYC, a rented number and a public HTTPS server.
The webhook code is ready and simulation-tested, but not live-tested.
Inbound only — no cold-call code, no SIM use, no fake calls. See
`telephony/README.md` for costs and the exact steps.

designed by charan
