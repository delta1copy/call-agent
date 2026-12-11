# Calling Agent Backend — Charan kosam simple steps

Idhi calling agent ki **backend**: database (SQLite), API, server meedha Telugu/English/Roman Telugu brain, Plivo webhook ready shape. Python matrame kavali — **pip install emi ledhu**, API key ledhu, paisalu ledhu.

## Ela run cheyali (Windows laptop)
1. `backend` folder lo **`start.bat`** double-click chey.
2. Black window open avuthundhi. Adhi close cheyaku.
3. Chrome lo **`http://127.0.0.1:8765`** open chey.
4. Business details marchi **Start call** nokki matladu leda type chey.
5. **End call** nokkithe call backend database lo save avuthundhi. Page refresh chesina dashboard lo malli kanipisthundhi.
6. Aapadaniki black window lo **Ctrl+C**.

Python ledhu ante: python.org nunchi install chey, install appudu **"Add Python to PATH"** tick chey.

`index.html` ni direct ga double-click chesina (`file://`) paatha demo alage pani chesthundhi — appudu data browser lone untundhi, backend ki velladhu. Backend nunchi open chesthe matrame database lo save avuthundhi.

## Files
- `server.py` — server + SQLite + API + Plivo webhooks
- `brain.py` — `index.html` lo brain ade logic, Python lo (English + Telugu script + Roman Telugu, peru/phone/date/time/service/price/hours/location/yes-no/unclear/human callback)
- `test_backend.py` — automated tests (`python test_backend.py`)
- `test_browser.py` — optional headless browser test (Playwright unte matrame; backend ki avasaram ledhu)
- `calling_agent.db` — first run appudu automatic ga create avuthundhi. **Ee file lone leads untayi, jagratha.**

## API (same laptop)
| Emi | Address |
|---|---|
| Health | `GET /api/health` |
| Agents | `POST/GET /api/agents`, `GET/PUT/PATCH /api/agents/<id>` |
| Brain | `POST /api/brain/start`, `POST /api/brain/reply` |
| Calls | `POST/GET /api/calls`, `GET /api/calls/<id>` |
| Transcripts | `GET/POST /api/calls/<id>/transcript` |
| Leads (phone unna calls) | `GET /api/leads` |
| Dashboard stats | `GET /api/stats` (leda `/api/dashboard/stats`) |
| CSV | `GET /api/export.csv` |
| Plivo (inbound) | `POST /webhooks/plivo/answer`, `/gather`, `/hangup` |

## Security — simple ga
- Nee laptop lone run chesthe emi set cheyalsina avasaram ledhu. Server `127.0.0.1` ki matrame open avuthundhi, kaani `ADMIN_TOKEN` ledhu kabatti warning chupisthundhi (local dev mode).
- Internet ki eppudaina pettentappudu **tappakunda** `ADMIN_TOKEN` set cheyali. Appudu dashboard API ki `X-Admin-Token` header kavali. Page nunchi dashboard load avvalante Chrome DevTools console lo okasari: `sessionStorage.setItem("callingAgent.adminToken","NEE_TOKEN")`
- Secrets code lo eppudu raayaku. Anni environment variables lone: `ADMIN_TOKEN`, `WEBHOOK_SECRET`, `PLIVO_AUTH_TOKEN`, `PUBLIC_BASE_URL`, `PORT`, `CALLING_AGENT_DB`.
- CORS local address ki matrame. Input validation undhi. Server bayataki emi call cheyadhu.

## Test chesindhi (2026-12-12, local matrame)
- `python test_backend.py` — **40/40 pass**: health, agents CRUD, Telugu + English + Roman Telugu full conversations, calls/leads/transcripts/stats/CSV, simulated Plivo answer+gather+hangup, auth reject/accept, validation errors, frontend served.
- Headless Chromium (`test_browser.py`) — **7/7 pass**: typed Roman Telugu call backend DB lo save ayyindhi, reload appudu malli vachindhi, `file://` kuda pani chesindhi, 0 page errors. Speech mock chesam, real mic kaadhu.
- Paatha `node ../test_brain.js` — **40/41**. Fail ayyina okka test "page lo network code undakudadhu" annadhi; ippudu page backend ki same-laptop `fetch` chesthundhi kabatti aa test paathadhi ayyindhi. Brain tests 40 anni pass. Test file marchaledhu.

## Honest limits — idhi chaduvu
- **Backend ready, kaani real phone calls inka ravu.** Live calls ki Plivo account + India KYC + rented number + public HTTPS address kavali. Ippudu avi levu, account/signup emi cheyaledhu.
- Plivo code **simulated ga matrame** test chesam. Real call eppudu raaledhu — **live-tested kaadhu**. Live mundhu: Plivo signature validation valla current docs prakaram raayali (code lo clear TODO undhi, guess cheyaledhu; ippudu `WEBHOOK_SECRET` gate matrame), Telugu ASR/voice support + pricing Plivo lo confirm cheyali.
- Deploy cheyaledhu. Nee laptop lone run avuthundhi.
- Outbound/cold calls code ledhu. SIM use ledhu, fake calls levu. Inbound matrame.
- Rule brain matrame, LLM kaadhu: keywords ardham avuthayi, free ga matlade natural Telugu kaadhu.
- Real mic + Telugu voice nee Chrome lo okasari test cheyali.
- Caller phone numbers/transcripts personal data: DB file jagrathaga pettu, evariki pampaku.

designed by charan
