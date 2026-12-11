"use strict";
/* Tests for the calling-agent brain. Run:  node test_brain.js
   No jsdom, no npm: reads the <script id="brain"> block out of index.html and evals it.
   Fixed clock: Saturday 2026-12-12 10:00 local, so tomorrow = 2026-12-13, Monday = 2026-12-14. */
const fs = require("fs"), path = require("path"), assert = require("assert");
const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
const m = html.match(/<script id="brain">([\s\S]*?)<\/script>/);
if (!m) { console.error('FAIL: <script id="brain"> not found in index.html'); process.exit(1); }
eval(m[1]);                       // sets globalThis.CallingAgent (no window in Node)
const CA = globalThis.CallingAgent;
const NOW = new Date(2026, 11, 12, 10, 0, 0);
const brain = (cfg) => { const b = CA.createBrain(cfg || { language: "en" }, { now: NOW }); b.start(); return b; };

let pass = 0, fail = 0;
function test(name, fn) {
  try { fn(); pass++; console.log("PASS  " + name); }
  catch (e) { fail++; console.log("FAIL  " + name + "\n      " + e.message); }
}

/* ---- greeting / disclosure ---- */
test("EN greeting discloses AI assistant, no other brand name", () => {
  const r = CA.createBrain({ language: "en" }, { now: NOW }).start();
  assert.match(r.text, /AI assistant, not a human/); assert.doesNotMatch(html, /Muse|ChatGPT|OpenAI/i);
});
test("Telugu greeting discloses AI, custom greeting keeps disclosure", () => {
  const r = CA.createBrain({ language: "te", greeting: "స్వాగతం!" }, { now: NOW }).start();
  assert.match(r.text, /స్వాగతం/); assert.match(r.text, /AI అసిస్టెంట్/);
});
test("footer credit present", () => assert.match(html, /designed by charan/));

/* ---- full conversations ---- */
test("EN full appointment, step by step", () => {
  const b = brain();
  assert.strictEqual(b.reply("I want to book an appointment").state, "service");
  assert.strictEqual(b.reply("general consultation").state, "date");
  assert.strictEqual(b.reply("tomorrow").state, "time");
  assert.strictEqual(b.reply("10 AM").state, "name");
  assert.strictEqual(b.reply("My name is Anita Rao").state, "phone");
  const c = b.reply("9876543210");
  assert.strictEqual(c.state, "confirm"); assert.strictEqual(c.qualified, true);
  const d = b.reply("yes");
  assert.strictEqual(d.done, true);
  assert.deepStrictEqual([d.slots.service, d.slots.date, d.slots.time, d.slots.name, d.slots.phone, d.slots.intent],
    ["General consultation", "2026-12-13", "10:00", "Anita Rao", "9876543210", "appointment"]);
});
test("Roman Telugu: everything in one sentence, then name+phone", () => {
  const b = brain({ language: "te" });
  const r = b.reply("repu sayamtram 5 ki dental appointment kavali");
  assert.deepStrictEqual([r.slots.service, r.slots.date, r.slots.time, r.state], ["Dental checkup", "2026-12-13", "17:00", "name"]);
  b.reply("na peru Ramesh");
  assert.strictEqual(b.reply("98765 43210").state, "confirm");
  assert.strictEqual(b.reply("sare avunu").done, true);
});
test("Telugu script full appointment with spoken Telugu phone", () => {
  const b = brain({ language: "te" });
  b.reply("రేపు అపాయింట్మెంట్ కావాలి");
  assert.strictEqual(b.reply("పళ్లు").slots.service, "Dental checkup");
  assert.strictEqual(b.reply("సాయంత్రం ఐదు గంటలకు").slots.time, "17:00");
  assert.strictEqual(b.reply("నా పేరు చరణ్").slots.name, "చరణ్");
  const c = b.reply("తొమ్మిది ఎనిమిది ఏడు ఆరు ఐదు నాలుగు మూడు రెండు ఒకటి సున్నా");
  assert.strictEqual(c.slots.phone, "9876543210"); assert.strictEqual(c.state, "confirm");
  assert.strictEqual(b.reply("అవును").done, true);
});
test("lead goal: no date/time asked", () => {
  const b = brain({ language: "en", goal: "lead" });
  assert.strictEqual(b.reply("dental kavali").state, "name");
  b.reply("Suresh"); assert.strictEqual(b.reply("9876543210").state, "confirm");
  const d = b.reply("ok"); assert.strictEqual(d.done, true); assert.strictEqual(d.slots.intent, "lead");
});
test("human callback (Roman) collects name+phone and finishes", () => {
  const b = brain();
  assert.strictEqual(b.reply("human tho matladali, callback cheyandi").state, "name");
  b.reply("na peru Priya");
  const d = b.reply("9876543210");
  assert.strictEqual(d.done, true); assert.strictEqual(d.slots.intent, "callback"); assert.strictEqual(d.qualified, true);
});
test("human callback (Telugu script)", () => {
  const b = brain({ language: "te" });
  assert.strictEqual(b.reply("మనిషితో మాట్లాడాలి").slots.intent, "callback");
});
test("confirm 'no' re-asks day, keeps name/phone", () => {
  const b = brain();
  b.reply("dental appointment tomorrow 5 pm"); b.reply("my name is Kiran"); b.reply("9876543210");
  const r = b.reply("no");
  assert.strictEqual(r.state, "date"); assert.strictEqual(r.slots.phone, "9876543210"); assert.strictEqual(r.slots.date, null);
  b.reply("monday"); assert.strictEqual(b.reply("11 am").state, "confirm");
  assert.strictEqual(b.reply("yes").slots.date, "2026-12-14");
});
test("service picked by number", () => {
  const b = brain(); b.reply("appointment");
  assert.strictEqual(b.reply("2").slots.service, "Dental checkup");
});
test("bare name answer", () => {
  const b = brain(); b.reply("dental appointment tomorrow 5 pm");
  assert.strictEqual(b.reply("Kavya Reddy").slots.name, "Kavya Reddy");
});

/* ---- information from editable knowledge ---- */
test("EN price of one service, then yes books it", () => {
  const b = brain();
  const r = b.reply("how much is a dental checkup?");
  assert.match(r.text, /₹300/);
  assert.strictEqual(b.reply("yes").state, "date");       // service remembered
});
test("Roman price list (entha)", () => {
  assert.match(brain().reply("prices entha?").text, /General consultation ₹500/);
});
test("Telugu script price (ధర ఎంత)", () => {
  assert.match(brain({ language: "te" }).reply("రక్త పరీక్ష ధర ఎంత?").text, /₹600/);
});
test("hours EN + Roman", () => {
  assert.match(brain().reply("what are your timings?").text, /9 AM to 9 PM/);
  assert.match(brain().reply("eppudu open chestaru?").text, /9 AM to 9 PM/);
});
test("location Roman + Telugu script", () => {
  assert.match(brain().reply("clinic ekkada undi?").text, /Hyderabad/);
  assert.match(brain({ language: "te" }).reply("మీ చిరునామా ఎక్కడ?").text, /Hyderabad/);
});
test("edited knowledge is what gets answered", () => {
  const b = brain({ language: "en", businessName: "Sri Salon", hours: "10 AM to 8 PM daily",
    location: "Ameerpet", services: CA.parseServices("Haircut | ₹250 | haircut, hair, juttu\nShave | ₹100 | shave") });
  assert.match(b.reply("juttu price entha").text, /Haircut is ₹250/);
  assert.match(brain({ language: "en", hours: "10 AM to 8 PM daily" }).reply("timings?").text, /10 AM to 8 PM/);
});
test("parseServices / servicesToText round trip", () => {
  const s = CA.parseServices("Haircut | ₹250 | hair, juttu\n\nShave | ₹100 |");
  assert.deepStrictEqual(s[0], { name: "Haircut", price: "₹250", keywords: ["hair", "juttu"] });
  assert.strictEqual(CA.parseServices(CA.servicesToText(s)).length, 2);
});

/* ---- phone ---- */
test("phone: +91, spaces, Telugu numerals", () => {
  assert.strictEqual(CA.extractPhone("+91 98765 43210"), "9876543210");
  assert.strictEqual(CA.extractPhone("౯౮౭౬౫౪౩౨౧౦"), "9876543210");
});
test("phone: spoken English digits", () =>
  assert.strictEqual(CA.extractPhone("nine eight seven six five four three two one zero"), "9876543210"));
test("phone: spoken Roman Telugu digits", () =>
  assert.strictEqual(CA.extractPhone("tommidi enimidi edu aaru aidu nalugu moodu rendu okati sunya"), "9876543210"));
test("phone: rejects short / non-mobile", () => {
  assert.strictEqual(CA.extractPhone("98765"), null);
  assert.strictEqual(CA.extractPhone("1234567890"), null);
});
test("short phone in call re-asks, does not save", () => {
  const b = brain(); b.reply("dental appointment tomorrow 5 pm"); b.reply("my name is Kiran");
  const r = b.reply("98765");
  assert.strictEqual(r.state, "phone"); assert.strictEqual(r.slots.phone, null); assert.match(r.text, /10-digit/);
});

/* ---- date / time ---- */
test("dates: today/ivvala/ఈరోజు, repu, ellundi", () => {
  assert.strictEqual(CA.extractDate("ivvala", NOW), "2026-12-12");
  assert.strictEqual(CA.extractDate("ఈరోజు", NOW), "2026-12-12");
  assert.strictEqual(CA.extractDate("repu", NOW), "2026-12-13");
  assert.strictEqual(CA.extractDate("ellundi", NOW), "2026-12-14");
  assert.strictEqual(CA.extractDate("day after tomorrow", NOW), "2026-12-14");
});
test("dates: weekdays EN / Roman / Telugu script", () => {
  assert.strictEqual(CA.extractDate("monday", NOW), "2026-12-14");
  assert.strictEqual(CA.extractDate("somavaram", NOW), "2026-12-14");
  assert.strictEqual(CA.extractDate("సోమవారం", NOW), "2026-12-14");
  assert.strictEqual(CA.extractDate("saturday", NOW), "2026-12-19");   // same weekday = next week
});
test("dates: explicit 20/12/2026 and 20 December", () => {
  assert.strictEqual(CA.extractDate("20/12/2026", NOW), "2026-12-20");
  assert.strictEqual(CA.extractDate("20 December", NOW), "2026-12-20");
});
test("times: am/pm, 5:30 pm, 17:00", () => {
  assert.strictEqual(CA.extractTime("10 am"), "10:00");
  assert.strictEqual(CA.extractTime("5:30 pm"), "17:30");
  assert.strictEqual(CA.extractTime("17:00"), "17:00");
  assert.strictEqual(CA.extractTime("12 pm"), "12:00");
});
test("times: Roman + Telugu script", () => {
  assert.strictEqual(CA.extractTime("sayamtram 5 ki"), "17:00");
  assert.strictEqual(CA.extractTime("udayam 10 gantalaku"), "10:00");
  assert.strictEqual(CA.extractTime("ఐదు గంటలకు"), "17:00");
  assert.strictEqual(CA.extractTime("aidu gantalaku"), "17:00");
});
test("times: bare answer only when asked; phone digits are not a time", () => {
  assert.strictEqual(CA.extractTime("5"), null);
  assert.strictEqual(CA.extractTime("5", true), "17:00");
  assert.strictEqual(CA.extractTime("11", true), "11:00");
  const b = brain(); b.reply("dental appointment tomorrow");   // asks time
  assert.strictEqual(b.reply("9876543210").slots.time, null);
});
test("formatTime", () => { assert.strictEqual(CA.formatTime("17:30"), "5:30 PM"); assert.strictEqual(CA.formatTime("10:00"), "10:00 AM"); });

/* ---- rough edges ---- */
test("unclear twice offers a human callback", () => {
  const b = brain();
  assert.match(b.reply("zzz qqq").text, /did not understand/);
  assert.match(b.reply("blorp glorp").text, /human/);
});
test("unclear mid-flow re-asks the same question", () => {
  const b = brain(); b.reply("appointment");
  const r = b.reply("xyzqq"); assert.strictEqual(r.state, "service"); assert.match(r.text, /did not understand/);
});
test("repeat: EN and Roman (malli cheppandi)", () => {
  const b = brain(); const a = b.reply("appointment").text;
  assert.strictEqual(b.reply("malli cheppandi").text, a);
  assert.strictEqual(b.reply("repeat please").text, a);
});
test("bye / dhanyavadalu ends politely, not qualified", () => {
  const r = brain().reply("dhanyavadalu, bye");
  assert.strictEqual(r.done, true); assert.strictEqual(r.qualified, false);
});
test("hello / namaskaram gets the menu, no fake intent", () => {
  const r = brain().reply("namaskaram");
  assert.strictEqual(r.state, "need"); assert.strictEqual(r.slots.intent, null);
});
test("'I am having fever' is a service, not a name", () => {
  const r = brain().reply("I am having fever, appointment kavali");
  assert.strictEqual(r.slots.name, null); assert.strictEqual(r.slots.service, "General consultation");
});
test("qualified needs name + phone + intent", () => {
  assert.strictEqual(CA.isQualified({ name: "A", phone: "9876543210", intent: "lead" }), true);
  assert.strictEqual(CA.isQualified({ name: "A", phone: null, intent: "lead" }), false);
  assert.strictEqual(CA.isQualified({ name: null, phone: "9876543210", intent: "lead" }), false);
});
test("Telugu replies are Telugu script, English replies are English", () => {
  assert.match(brain({ language: "te" }).reply("appointment kavali").text, /[\u0C00-\u0C7F]/);
  assert.doesNotMatch(brain({ language: "en" }).reply("appointment").text, /[\u0C00-\u0C7F]/);
});
test("empty input does not crash or advance", () => {
  const b = brain(); assert.strictEqual(b.reply("").state, "need");
});
test("no network / API key code in the page", () => {
  assert.doesNotMatch(html, /fetch\(|XMLHttpRequest|api[_-]?key|https?:\/\//i);
});

console.log(`\n${pass} passed, ${fail} failed, ${pass + fail} cases`);
process.exit(fail ? 1 : 0);
