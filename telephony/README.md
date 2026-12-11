# Telephony adapter — Plivo inbound (UNTESTED LIVE)

`plivo_server.py` is a documented, stdlib-only webhook that answers an
inbound Plivo call with XML (`<Speak>`/`<GetInput>`) and runs the same
appointment/enquiry rule flow as the browser demo. **No Plivo account
exists, no number exists, no real call has been made.** Local simulated
webhook test: `python3 plivo_server.py --self-test` → 14/14 passed
(2026-12-12). That proves our XML/flow logic only, not Plivo behaviour
(no-input timeout handling, `en-IN` ASR support and signature validation
must be verified on the first real test call).

**Inbound only. No outbound/cold-call code. AI + recording disclosure is
the first thing the caller hears. A saved lead is a request, never a
confirmed booking.**

⚠️ **Cost trap:** `<GetInput>` speech = Plivo ASR at ₹1.70/15 sec
(₹6.80/min continuous, per plan) vs the ₹0.38/min line. Use this adapter
only as a short bridge/test. Production = Pipecat + Sarvam (below).

## "Free AI calling agent" claims — checked 2026-12-12

**Legit free**
- Browser speech: Web Speech API, no key/backend — but Chrome sends audio
  to Google's recognizer; it is a demo, not a phone line.
  https://www.assemblyai.com/blog/speech-recognition-javascript-web-speech-api
- Open-source code: Pipecat (BSD-2) etc. — code free, hosting/voice/line not.
  https://github.com/pipecat-ai/pipecat
- Small trials/credits: e.g. Outpero 50 signup credits, Vapi $5 / Retell $10
  one-time credits (vendor/secondary pages); telephony billed after.
  https://outpero.com/blog/best-free-ai-calling-agents-india ·
  https://www.lumay.ai/blogs/10-best-no-code-ai-voice-agent-platforms-with-free-plans
- Honest summary: "What you cannot get for free is the phone line itself…
  Telephony is the part that always carries a cost."
  https://vexyl.ai/free-ai-calling-agent-india/

**Fake / dangerous — do not touch**
- "Free unlimited PSTN/+91 numbers or minutes": every real Indian minute is
  billed by a licensed operator; free forever = someone else's stolen/grey
  route, trial-credit farming, or a lead-harvesting scam.
- SIM gateways / SIM boxes / bot farms for cold calls: illegal grey routes in
  India; DoT/police actively raid them (Chennai, Nov 2026: SIM boxes + 182
  SIMs seized, arrests). https://www.bridgei2p.com/voip-service-providers-india-international-calling/ ·
  https://themainstream.co.in/tamil-nadu-police-seize-11-sim-boxes/
- Cold AI calling from normal 10-digit numbers: TRAI treats autonomous AI
  sales calls as promotional robo-calls — registered 140-series, DLT,
  consent, DND; violations can bar all outgoing lines 15 days, then
  disconnect/blacklist for a year. https://zian.ai/is-ai-cold-calling-legal-india-trai/ ·
  https://mantisai.in/resources/trai-cold-calling-rules
- Instagram reels showing "AI calls 1,000 leads free" usually hide the paid
  carrier, US numbers, or a staged browser demo. Ask: which licensed carrier,
  which number series, what per-minute bill? No answer = not real.

Research, not legal advice. Confirm category rules with the provider in writing.

## Exact Plivo costs (from ../../outpero-like-call-agent/plan.md, checked 2026-12-12)

| Item | Cost |
|---|---|
| India domestic number (landline series, e.g. 080/022 — no +91 mobile) | ₹200/month (+18% GST = ₹236) |
| Inbound/outbound minutes | ₹0.38/min, 30-sec pulse, audio streaming included |
| Minimum recharge | ₹2,000 (GST/fees on top or inside — UNCONFIRMED; if on top ₹2,360+) |
| Recording | ₹0, 90-day storage |
| Plivo ASR (this adapter's GetInput) | ₹1.70/15 sec = ₹6.80/min continuous — avoid in production |
| Bangalore server (2GiB) | ~₹1,345/month incl. reported GST |
| Sarvam Telugu STT / TTS | ₹0.49/min / ₹20 per 10,000 chars (~₹0.90/call-min) |

Realistic first live month ≈ ₹3,700, not ₹2,000. Sources in plan.md.

## What only Charan (or the client) must do — in order

Account signup, payment and OTPs are always done by the account owner personally.

1. **Sell first:** show the ₹0 browser demo, take 50% setup advance. Clean
   model = client owns KYC/number (Plivo reseller rule: separate KYC per
   customer; never lend one number to many shops).
2. **Udyam** (if own test): free proprietor registration, Aadhaar OTP + PAN,
   done by Charan himself. Plivo KYC accepts ONE of: active GST certificate,
   Certificate of Incorporation, or Udyam certificate. Business PAN alone is
   NOT accepted. https://www.plivo.com/docs/numbers/rent-india-numbers
3. **Before paying, get Plivo's written answers:** (a) Udyam-only,
   GST-unregistered profile accepted? (their taxes page says "GSTIN required
   in account profile" — conflict); (b) is 18% GST + gateway fee on top of the
   ₹2,000 recharge or inside it?; (c) India media anchoring for AI streaming
   (both legs must stay in India or calls fail) + any 2026 A2P declaration for
   inbound AI?; (d) category ruling for the exact script.
4. **Account + KYC:** India-region Plivo account, upload KYC (080/022 review
   typically ~5 min per docs), recharge, rent 1 number. Caller ID must be the
   rented number.
5. **DLT/140 only if ever promotional:** active GST + Tata DLT Principal
   Entity/Telemarketer + voice header/template + explicit consent + DND
   scrubbing, ~5–10 business days. Effectively closed now — do not promise
   cold calling to any client.
6. **Wire it:** India-hosted server + HTTPS domain; env vars set on the server
   (see `plivo_server.py` header; keys via secure flow only); Plivo Application
   Answer URL `POST {PUBLIC_BASE_URL}/answer`, Hangup URL `.../hangup`;
   attach the number. First calls: Charan himself dialling in, check
   disclosure, no-input behaviour, ASR language, lead file, and the actual bill.

## Upgrade path: Pipecat + Sarvam (natural Telugu, later)

Replace this XML turn-taking with real audio streaming: Plivo streams call
audio over WebSocket to one Pipecat Python process (free, BSD-2, Plivo
serializer exists) → Sarvam Saaras Telugu STT (₹0.49/min) → cheap LLM or rule
brain → Sarvam Bulbul Telugu TTS (~₹0.90/call-min) → audio back. Gains:
barge-in, low latency, real Telugu, ~₹2.00/min variable all-in estimate vs
₹6.80/min Plivo ASR alone. Prerequisites before building: a paying client,
text audit of Pipecat/dependencies (no unvetted code), Sarvam account/keys by
Charan via secure flow, India-pinned server, load/latency test, human-transfer
fallback. Docs: https://github.com/pipecat-ai/pipecat ·
https://docs.pipecat.ai/api-reference/server/services/stt/sarvam ·
https://docs.pipecat.ai/api-reference/server/services/tts/sarvam
