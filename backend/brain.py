#!/usr/bin/env python3
"""Server-side port of the <script id="brain"> logic in ../index.html.

Pure rule brain: no network, no API key, no third-party packages.
Understands English + Telugu script + Roman Telugu keywords and replies
in config language ("te" = Telugu script, "en" = English). Wording,
keywords and flow are copied from index.html so browser and server behave
the same. The one deliberate difference: impossible explicit dates such as
31/02 return None here instead of JavaScript Date overflow.

designed by charan
"""
import copy
import re
from datetime import date, datetime, timedelta

DEFAULTS = {
    "businessName": "City Care Clinic",
    "language": "te",
    "greeting": "",
    "goal": "appointment",
    "hours": "9 AM to 9 PM, Monday to Saturday (sample - edit this)",
    "location": "Main Road, Hyderabad (sample - edit this)",
    "services": [
        {"name": "General consultation", "price": "₹500", "keywords": ["general", "consultation", "doctor", "checkup", "check up", "fever", "jwaram", "జ్వరం", "డాక్టర్", "సంప్రదింపు"]},
        {"name": "Dental checkup", "price": "₹300", "keywords": ["dental", "tooth", "teeth", "pallu", "panti", "పళ్లు", "పంటి", "దంత"]},
        {"name": "Blood test", "price": "₹600", "keywords": ["blood", "rakta", "raktam", "రక్త", "lab test", "sugar test"]},
    ],
}


def default_config():
    return copy.deepcopy(DEFAULTS)


def parse_services(text):
    out = []
    for line in re.split(r"\n+", str(text or "")):
        line = line.strip()
        if not line:
            continue
        p = [x.strip() for x in line.split("|")]
        s = {"name": p[0], "price": p[1] if len(p) > 1 else "",
             "keywords": [x.strip().lower() for x in (p[2] if len(p) > 2 else "").split(",") if x.strip()]}
        if s["name"]:
            out.append(s)
    return out


TE_DIGITS = {"౦": "0", "౧": "1", "౨": "2", "౩": "3", "౪": "4", "౫": "5", "౬": "6", "౭": "7", "౮": "8", "౯": "9"}


def norm(t):
    t = "" if t is None else str(t)
    t = t.lower()
    t = re.sub(r"[౦-౯]", lambda m: TE_DIGITS[m.group(0)], t)
    return re.sub(r"\s+", " ", t.replace("’", "'").replace("'", "'")).strip()


def has(t, words):
    return any(k in t for k in words)


KW = {
    "appointment": ["appointment", "book", "booking", "slot", "doctor ni kalavali", "kalavali", "kalavalanukuntunna", "అపాయింట్‌మెంట్", "అపాయింట్మెంట్", "కలవాలి", "బుక్"],
    "lead": ["enquiry", "inquiry", "details kavali", "information", "interested", "call back cheyandi", "వివరాలు కావాలి", "వివరాలు"],
    "price": ["price", "cost", "charge", "fees", "fee", "how much", "entha", "en tha", "ధర", "ఎంత", "ఫీజు", "ఖర్చు"],
    "hours": ["timing", "timings", "hours", "open", "close", "eppudu open", "samayam", "వేళలు", "సమయం", "ఎప్పుడు తెరుస్తారు", "తెరుస్తారు"],
    "location": ["location", "address", "where", "ekkada", "direction", "ఎక్కడ", "చిరునామా", "అడ్రస్"],
    "human": ["human", "real person", "talk to a person", "manager", "staff", "manishi", "manushulu", "callback", "call back", "మనిషి", "మేనేజర్", "కాల్ బ్యాక్", "మాట్లాడాలి మనిషితో"],
    "repeat": ["repeat", "say again", "malli cheppandi", "malli cheppu", "ardam kaledu", "artham kaledu", "మళ్ళీ చెప్పండి", "మళ్లీ చెప్పండి", "అర్థం కాలేదు", "pardon"],
    "bye": ["bye", "goodbye", "thank you", "thanks", "dhanyavadalu", "ధన్యవాదాలు", "సెలవు", "that's all", "thats all", "anthe"],
    "yes": ["yes", "yeah", "yep", "ok", "okay", "sure", "correct", "avunu", "sare", "haa", "aunu", "అవును", "సరే", "ఓకే", "కరెక్ట్"],
    "no": ["no ", "nope", "not correct", "wrong", "vaddu", "kadu", "kaadu", "వద్దు", "కాదు", "తప్పు"],
    "hello": ["hello", "hi ", "namaste", "namaskaram", "నమస్కారం", "హలో", "good morning", "good evening", "good afternoon"],
}


def has_word(t, words):
    for k in words:
        k = k.strip()
        if re.fullmatch(r"[a-z' ]+", k):
            if re.search(r"\b" + k.replace(" ", r"\s+") + r"\b", t):
                return True
        elif k in t:
            return True
    return False


def is_yes(t):
    return has_word(t, KW["yes"])


def is_no(t):
    return bool(re.match(r"\s*(no|vaddu|kadu|kaadu)\b", t)) or has_word(t, KW["no"])


DIGIT_WORDS = {"zero": "0", "oh": "0", "sunya": "0", "sunna": "0", "సున్నా": "0",
               "one": "1", "okati": "1", "ఒకటి": "1", "two": "2", "rendu": "2", "రెండు": "2",
               "three": "3", "moodu": "3", "mudu": "3", "మూడు": "3",
               "four": "4", "nalugu": "4", "నాలుగు": "4", "five": "5", "aidu": "5", "ayidu": "5", "ఐదు": "5",
               "six": "6", "aaru": "6", "aru": "6", "ఆరు": "6",
               "seven": "7", "edu": "7", "yedu": "7", "ఏడు": "7", "eight": "8", "enimidi": "8", "ఎనిమిది": "8",
               "nine": "9", "tommidi": "9", "తొమ్మిది": "9"}


def extract_phone(text):
    t = norm(text)
    tokens = [x for x in re.sub(r"[^a-z0-9ఀ-౿+ ]", " ", t).split() if x]
    run = best = ""
    for tok in tokens:
        if tok in DIGIT_WORDS:
            run += DIGIT_WORDS[tok]
        elif re.fullmatch(r"\d+", tok):
            run += tok
        else:
            if len(run) > len(best):
                best = run
            run = ""
    if len(run) > len(best):
        best = run
    candidates = []
    compact = re.sub(r"[\s\-()]", "", t)
    for m in re.finditer(r"(?:\+91|91|0)?([6-9]\d{9})(?!\d)", compact):
        candidates.append(m.group(1))
    if len(best) >= 10:
        b = re.sub(r"^(91|0)(?=[6-9]\d{9}$)", "", best)
        if re.fullmatch(r"[6-9]\d{9}", b):
            candidates.append(b)
        elif len(b) > 10 and re.fullmatch(r"[6-9]\d{9}", b[-10:]):
            candidates.append(b[-10:])
    return candidates[0] if candidates else None


def looks_like_phone_attempt(text):
    t = norm(text)
    if re.search(r"\d{5,}", re.sub(r"[\s\-]", "", t)):
        return True
    n = len([w for w in t.split() if w in DIGIT_WORDS])
    return n >= 5 or has(t, ["phone", "number", "mobile", "ఫోన్", "నంబర్"])


WEEKDAYS = [
    ["sunday", "adivaram", "ఆదివారం"], ["monday", "somavaram", "సోమవారం"],
    ["tuesday", "mangalavaram", "మంగళవారం"], ["wednesday", "budhavaram", "బుధవారం"],
    ["thursday", "guruvaram", "గురువారం"], ["friday", "sukravaram", "శుక్రవారం"],
    ["saturday", "sanivaram", "శనివారం"]]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def _as_date(now):
    if now is None:
        return date.today()
    if isinstance(now, datetime):
        return now.date()
    if isinstance(now, str):
        return datetime.fromisoformat(now.replace("Z", "+00:00")).date()
    return now


def extract_date(text, now=None):
    t, now = norm(text), _as_date(now)
    if has(t, ["day after tomorrow", "ellundi", "ఎల్లుండి"]):
        return (now + timedelta(days=2)).isoformat()
    if has(t, ["tomorrow", "repu", "రేపు"]):
        return (now + timedelta(days=1)).isoformat()
    if has(t, ["today", "ivvala", "ivala", "ఈరోజు", "ఇవాళ"]):
        return now.isoformat()
    js_day = (now.weekday() + 1) % 7  # JS getDay(): Sunday=0
    for i in range(7):
        if has(t, WEEKDAYS[i]):
            diff = (i - js_day + 7) % 7 or 7  # same weekday = next week
            return (now + timedelta(days=diff)).isoformat()
    m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b", t)
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        y = (2000 + int(m.group(3)) if int(m.group(3)) < 100 else int(m.group(3))) if m.group(3) else now.year
        try:
            d = date(y, int(m.group(2)), int(m.group(1)))
            if not m.group(3) and d < now:
                d = date(y + 1, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        return d.isoformat()
    for j in range(12):
        r1 = r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + MONTHS[j][:3] + r"[a-z]*\b"
        r2 = r"\b" + MONTHS[j][:3] + r"[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b"
        mm = re.search(r1, t) or re.search(r2, t)
        if mm and 1 <= int(mm.group(1)) <= 31:
            try:
                d = date(now.year, j + 1, int(mm.group(1)))
                if d < now:
                    d = date(now.year + 1, j + 1, int(mm.group(1)))
            except ValueError:
                return None
            return d.isoformat()
    return None


NUM_WORDS = {"one": 1, "okati": 1, "ఒకటి": 1, "two": 2, "rendu": 2, "రెండు": 2, "three": 3, "moodu": 3, "mudu": 3, "మూడు": 3,
             "four": 4, "nalugu": 4, "నాలుగు": 4, "five": 5, "aidu": 5, "ayidu": 5, "ఐదు": 5, "six": 6, "aaru": 6, "aru": 6, "ఆరు": 6,
             "seven": 7, "edu": 7, "yedu": 7, "ఏడు": 7, "eight": 8, "enimidi": 8, "ఎనిమిది": 8, "nine": 9, "tommidi": 9, "తొమ్మిది": 9,
             "ten": 10, "padi": 10, "పది": 10, "eleven": 11, "padakond": 11, "padakondu": 11, "పదకొండు": 11,
             "twelve": 12, "pannendu": 12, "పన్నెండు": 12}


def _to24(h, minute, period):
    if h < 0 or h > 23 or minute < 0 or minute > 59:
        return None
    if period == "pm" and h < 12:
        h += 12
    elif period == "am" and h == 12:
        h = 0
    elif not period and 1 <= h <= 8:
        h += 12  # bare "5" at a clinic = 5 PM; 9-12 stay morning/noon
    return "%02d:%02d" % (h, minute)


def extract_time(text, bare_allowed=False):
    t = norm(text)
    period = None
    if re.search(r"\b(pm|p\.m)\b", t) or has(t, ["evening", "sayamtram", "sayamthram", "సాయంత్రం", "afternoon", "madhyahnam", "మధ్యాహ్నం", "night", "ratri", "రాత్రి"]):
        period = "pm"
    elif re.search(r"\b(am|a\.m)\b", t) or has(t, ["morning", "udayam", "ఉదయం", "poddunna", "పొద్దున్న"]):
        period = "am"
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
    if m:
        return _to24(int(m.group(1)), int(m.group(2)), "x" if int(m.group(1)) > 12 else period)
    m = re.search(r"\b(\d{1,2})\s*(?:am|pm|a\.m|p\.m|o'?clock|gantalaku|gantalu|gantalki|గంటలకు|గంటలు)(?![a-z0-9])", t)
    if m:
        return _to24(int(m.group(1)), 0, period)
    m = re.search(r"\b(\d{1,2})\s+(?:ki|కు)(?![a-z0-9])", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return _to24(int(m.group(1)), 0, period)
    if period:
        m = re.search(r"\b(\d{1,2})\b", t)
        if m and 1 <= int(m.group(1)) <= 12:
            return _to24(int(m.group(1)), 0, period)
    tokens = re.sub(r"[.,!?]", " ", t).split()
    for i, tok in enumerate(tokens):
        if tok not in NUM_WORDS:
            continue
        around = " ".join(tokens[max(0, i - 2):i + 3])
        if bare_allowed or period or has(around, ["ganta", "గంట", "clock", " ki", "కు", "at "]):
            return _to24(NUM_WORDS[tok], 30 if has(t, ["half", "30", "సగం", "న్నర"]) and bare_allowed else 0, period)
    if bare_allowed:
        m = re.search(r"\b(\d{1,2})\b", t)
        if m and 1 <= int(m.group(1)) <= 12:
            return _to24(int(m.group(1)), 0, period)
    return None


def format_time(hhmm):
    if not hhmm:
        return ""
    p = hhmm.split(":")
    h = int(p[0])
    return "%d:%s %s" % (h % 12 or 12, p[1], "PM" if h >= 12 else "AM")


NAME_BLOCK = ["having", "feeling", "not", "calling", "looking", "suffering", "from", "here", "sick", "ill", "a", "the", "in", "pain", "repu", "ivvala", "appointment", "doctor", "రేపు", "ఈరోజు", "డాక్టర్", "అపాయింట్మెంట్"]


def clean_name(s):
    s = re.sub(r"[.,!?]+$", "", str(s or "")).strip()
    s = re.split(r"\b(?:phone|number|mobile|and|my|appointment|kavali|ఫోన్|నంబర్)\b", s, flags=re.I)[0].strip()
    words = [w for w in s.split() if w][:3]
    if not words or words[0].lower() in NAME_BLOCK:
        return None
    if any(re.search(r"\d", w) for w in words):
        return None
    return " ".join(w[0].upper() + w[1:].lower() if re.fullmatch(r"[a-z]+", w, re.I) else w for w in words)


def extract_name(text):
    raw = str(text or "").strip()
    pats = [(r"(?:my name is|name is|this is)\s+(.+)", re.I), (r"\bi am\s+(.+)", re.I),
            (r"\bi'm\s+(.+)", re.I), (r"(?:naa? peru|na peru|nenu)\s+(.+)", re.I),
            (r"(?:నా పేరు|నేను)\s+(.+)", 0)]
    for pat, flags in pats:
        m = re.search(pat, raw, flags)
        if m:
            n = clean_name(m.group(1))
            if n:
                return n
    return None


def match_service(text, services):
    t, best, best_len = norm(text), None, 0
    for s in services or []:
        for k in [str(s.get("name", "")).lower()] + list(s.get("keywords") or []):
            k = str(k).lower().strip()
            if k and k in t and len(k) > best_len:
                best, best_len = s, len(k)
    return best


def is_qualified(slots):
    return bool(slots and slots.get("name") and slots.get("phone") and slots.get("intent"))


S = {
    "en": {
        "disclose": lambda b: "Hello, thank you for calling " + b + ". I am an AI assistant, not a human.",
        "how": "How can I help you — an appointment, prices, timings, or our location?",
        "service": lambda lst: "Which service do you need? " + lst + ".",
        "date": "Which day works for you? You can say today, tomorrow, or a day like Monday.",
        "time": "What time? For example, 10 AM or 5 in the evening.",
        "name": "May I know your name, please?",
        "phone": "Please tell me your 10-digit mobile number.",
        "phoneBad": "That number does not look complete. Please say your 10-digit mobile number slowly, one digit at a time.",
        "unclear": "Sorry, I did not understand that.",
        "offerCallback": "If you prefer, say 'human' and our staff will call you back.",
        "priceOne": lambda s: s["name"] + " is " + (s.get("price") or "priced at the clinic") + ".",
        "priceAll": lambda x: "Our prices: " + x + ".",
        "hours": lambda x: "We are open " + x + ".",
        "location": lambda x: "We are at " + x + ".",
        "wantAppt": "Would you like me to book an appointment?",
        "confirm": lambda x: "Please confirm: " + x + ". Is that correct? Say yes or no.",
        "change": "No problem. Let us fix the day and time.",
        "booked": lambda x: "Done. Your appointment request is saved: " + x + ". Our team will confirm on your mobile. Thank you!",
        "leadDone": lambda x: "Thank you. Your details are saved: " + x + ". Our team will call you shortly.",
        "callbackDone": "Thank you. I have noted it — a person from our team will call you back on this number.",
        "human": "Sure, I will arrange a call back from our staff.",
        "bye": "Thank you for calling. Take care, goodbye!",
        "doneAlready": "This call is finished. Thank you!"},
    "te": {
        "disclose": lambda b: "నమస్కారం, " + b + " కు కాల్ చేసినందుకు ధన్యవాదాలు. నేను ఒక AI అసిస్టెంట్‌ని, మనిషిని కాదు.",
        "how": "నేను మీకు ఎలా సహాయం చేయగలను — అపాయింట్‌మెంట్, ధరలు, వేళలు, లేదా మా చిరునామా?",
        "service": lambda lst: "మీకు ఏ సేవ కావాలి? " + lst + ".",
        "date": "మీకు ఏ రోజు వీలవుతుంది? ఈరోజు, రేపు, లేదా సోమవారం లాంటి రోజు చెప్పండి.",
        "time": "ఏ సమయానికి? ఉదాహరణకు ఉదయం 10 గంటలు, లేదా సాయంత్రం 5 గంటలు.",
        "name": "మీ పేరు చెప్పగలరా?",
        "phone": "మీ 10 అంకెల మొబైల్ నంబర్ చెప్పండి.",
        "phoneBad": "ఆ నంబర్ పూర్తిగా లేదు. మీ 10 అంకెల మొబైల్ నంబర్ నెమ్మదిగా, ఒక్కో అంకె చెప్పండి.",
        "unclear": "క్షమించండి, నాకు అర్థం కాలేదు.",
        "offerCallback": "మీకు కావాలంటే 'మనిషి' అని చెప్పండి, మా సిబ్బంది మీకు తిరిగి కాల్ చేస్తారు.",
        "priceOne": lambda s: s["name"] + " ధర " + (s.get("price") or "క్లినిక్‌లో చెబుతాము") + ".",
        "priceAll": lambda x: "మా ధరలు: " + x + ".",
        "hours": lambda x: "మా వేళలు: " + x + ".",
        "location": lambda x: "మా చిరునామా: " + x + ".",
        "wantAppt": "మీకు అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "confirm": lambda x: "దయచేసి నిర్ధారించండి: " + x + ". ఇది కరెక్టేనా? అవును లేదా కాదు చెప్పండి.",
        "change": "పర్వాలేదు. రోజు, సమయం మారుద్దాం.",
        "booked": lambda x: "అయిపోయింది. మీ అపాయింట్‌మెంట్ వివరాలు సేవ్ అయ్యాయి: " + x + ". మా టీమ్ మీ మొబైల్‌కు నిర్ధారిస్తుంది. ధన్యవాదాలు!",
        "leadDone": lambda x: "ధన్యవాదాలు. మీ వివరాలు సేవ్ అయ్యాయి: " + x + ". మా టీమ్ త్వరలో మీకు కాల్ చేస్తుంది.",
        "callbackDone": "ధన్యవాదాలు. నేను నోట్ చేశాను — మా టీమ్ నుంచి ఒకరు ఈ నంబర్‌కు తిరిగి కాల్ చేస్తారు.",
        "human": "సరే, మా సిబ్బంది నుంచి కాల్ బ్యాక్ ఏర్పాటు చేస్తాను.",
        "bye": "కాల్ చేసినందుకు ధన్యవాదాలు. జాగ్రత్తగా ఉండండి!",
        "doneAlready": "ఈ కాల్ ముగిసింది. ధన్యవాదాలు!"},
}


class Brain:
    def __init__(self, config=None, now=None):
        self.cfg = {**default_config(), **(config or {})}
        if not self.cfg.get("services"):
            self.cfg["services"] = default_config()["services"]
        self.L = S["en" if self.cfg.get("language") == "en" else "te"]
        self._now = now  # injectable for tests
        self.slots = {"name": None, "phone": None, "service": None, "date": None, "time": None, "intent": None}
        self.state, self.last, self.unclear_count = "need", "", 0
        self.pending_offer, self.finished = False, False

    # session persistence (server stores this JSON in SQLite)
    def to_dict(self):
        return {"slots": self.slots, "state": self.state, "last": self.last,
                "unclear_count": self.unclear_count, "pending_offer": self.pending_offer,
                "finished": self.finished}

    @classmethod
    def from_dict(cls, config, data, now=None):
        b = cls(config, now=now)
        data = data or {}
        b.slots.update(data.get("slots") or {})
        b.state = data.get("state", "need")
        b.last = data.get("last", "")
        b.unclear_count = int(data.get("unclear_count", 0))
        b.pending_offer = bool(data.get("pending_offer"))
        b.finished = bool(data.get("finished"))
        return b

    def _clock(self):
        return _as_date(self._now)

    def _service_list(self):
        return ", ".join("%d) %s%s" % (i + 1, s["name"], " " + s["price"] if s.get("price") else "")
                         for i, s in enumerate(self.cfg["services"]))

    def _summary(self):
        bits = []
        if self.slots["service"]:
            bits.append(self.slots["service"])
        if self.slots["date"]:
            bits.append(self.slots["date"])
        if self.slots["time"]:
            bits.append(format_time(self.slots["time"]))
        if self.slots["name"]:
            bits.append(self.slots["name"])
        if self.slots["phone"]:
            bits.append(self.slots["phone"])
        return ", ".join(bits)

    def _missing(self):
        if self.slots["intent"] == "callback":
            keys = ["name", "phone"]
        elif self.cfg.get("goal") == "lead":
            keys = ["service", "name", "phone"]
        else:
            keys = ["service", "date", "time", "name", "phone"]
        return [k for k in keys if not self.slots[k]]

    def _ask(self, k):
        if k == "service":
            return self.L["service"](self._service_list())
        return self.L.get(k) if k in ("date", "time", "name", "phone") else self.L["how"]

    def _out(self, text):
        self.last = text
        return {"text": text, "state": self.state, "done": self.finished,
                "slots": dict(self.slots), "qualified": is_qualified(self.slots)}

    def _next(self, prefix=""):
        m = self._missing()
        pre = prefix + " " if prefix else ""
        if m:
            self.state = m[0]
            return self._out(pre + self._ask(m[0]))
        if self.slots["intent"] == "callback":
            self.state, self.finished = "done", True
            return self._out(pre + self.L["callbackDone"])
        self.state = "confirm"
        return self._out(pre + self.L["confirm"](self._summary()))

    def start(self):
        g = (self.cfg.get("greeting") or "").strip()
        head = (g + " " if g else "") + self.L["disclose"](self.cfg["businessName"])
        self.state = "need"
        return self._out(head + " " + self.L["how"])

    def get_state(self):
        return {"state": self.state, "done": self.finished, "slots": dict(self.slots),
                "qualified": is_qualified(self.slots)}

    def reply(self, inp):
        raw, L, cfg, slots = str(inp or "").strip(), self.L, self.cfg, self.slots
        t = norm(raw)
        if self.finished:
            return self._out(L["doneAlready"])
        if not t:
            return self._out(L["unclear"] + " " + (L["how"] if self.state == "need" else self._ask(self.state)))
        if has(t, KW["repeat"]):
            return self._out(self.last or L["how"])

        wants_human = has(t, KW["human"])
        wants_appt = has(t, KW["appointment"])
        info_price, info_hours, info_loc = has(t, KW["price"]), has(t, KW["hours"]), has(t, KW["location"])

        if has(t, KW["bye"]) and not wants_appt and not wants_human and self.state != "confirm":
            self.state, self.finished = "done", True
            return self._out(L["bye"])

        got = False
        ph = extract_phone(raw)
        if ph:
            slots["phone"], got = ph, True
        svc = match_service(raw, cfg["services"])
        if svc and self.state != "confirm":
            slots["service"], got = svc["name"], True
        d = extract_date(raw, self._clock())
        if d:
            slots["date"], got = d, True
        tm = None if ph else extract_time(raw, self.state == "time")
        if tm:
            slots["time"], got = tm, True
        nm = extract_name(raw)
        if nm:
            slots["name"], got = nm, True

        if wants_human:
            slots["intent"], self.pending_offer, self.unclear_count = "callback", False, 0
            return self._next(L["human"])

        if self.state == "confirm" and not (info_price or info_hours or info_loc):
            if is_yes(t) and not is_no(t):
                self.state, self.finished = "done", True
                return self._out(L["leadDone"](self._summary()) if cfg.get("goal") == "lead"
                                 else L["booked"](self._summary()))
            if is_no(t):
                if cfg.get("goal") == "lead":
                    slots["service"] = None
                    return self._next(L["change"])
                slots["date"], slots["time"] = d or None, tm or None
                return self._next(L["change"])
            if got:
                return self._next("")
            return self._out(L["unclear"] + " " + L["confirm"](self._summary()))

        if info_price or info_hours or info_loc:
            bits = []
            if info_price:
                bits.append(L["priceOne"](svc) if svc else L["priceAll"](
                    ", ".join(s["name"] + " " + (s.get("price") or "") for s in cfg["services"])))
            if info_hours:
                bits.append(L["hours"](cfg["hours"]))
            if info_loc:
                bits.append(L["location"](cfg["location"]))
            self.unclear_count = 0
            if wants_appt:
                slots["intent"] = "lead" if cfg.get("goal") == "lead" else "appointment"
                return self._next(" ".join(bits))
            if slots["intent"]:
                return self._next(" ".join(bits))
            self.pending_offer, self.state = True, "need"
            return self._out(" ".join(bits) + " " + L["wantAppt"])

        if self.pending_offer:
            if is_yes(t) and not is_no(t):
                self.pending_offer = False
                slots["intent"] = "lead" if cfg.get("goal") == "lead" else "appointment"
                return self._next("")
            if is_no(t):
                self.pending_offer, self.state = False, "need"
                return self._out(L["how"])
            self.pending_offer = False

        if wants_appt or has(t, KW["lead"]) or (svc and not slots["intent"] and self.state == "need"
                                                and has(t, ["kavali", "want", "need", "కావాలి", "చేయించుకోవాలి"])):
            slots["intent"] = "lead" if cfg.get("goal") == "lead" else "appointment"
            self.unclear_count = 0

        if not slots["intent"] and (got or self.state != "need"):
            slots["intent"] = "lead" if cfg.get("goal") == "lead" else "appointment"
        if self.state == "service" and not slots["service"]:
            mnum = re.search(r"\b([1-9])\b", t)
            first = t.split()[0] if t.split() else ""
            idx = int(mnum.group(1)) - 1 if mnum else (NUM_WORDS[first] - 1 if NUM_WORDS.get(first) else -1)
            if 0 <= idx < len(cfg["services"]):
                slots["service"], got = cfg["services"][idx]["name"], True
        if self.state == "name" and not slots["name"] and not has(t, KW["appointment"]):
            bare = clean_name(raw)
            if bare and len(raw.split()) <= 4 and not is_yes(t) and not is_no(t):
                slots["name"], got = bare, True
        if self.state == "phone" and not slots["phone"] and looks_like_phone_attempt(raw):
            return self._out(L["phoneBad"])

        if not slots["intent"]:
            if has(" " + t + " ", KW["hello"]):
                return self._out(L["how"])
            self.unclear_count += 1
            return self._out(L["unclear"] + " " + L["how"] + (" " + L["offerCallback"] if self.unclear_count >= 2 else ""))
        if not got and self.state != "need" and not wants_appt:
            self.unclear_count += 1
            m2 = self._missing()
            if m2:
                self.state = m2[0]
                return self._out(L["unclear"] + " " + self._ask(m2[0]) +
                                 (" " + L["offerCallback"] if self.unclear_count >= 2 else ""))
        self.unclear_count = 0 if got else self.unclear_count
        return self._next("")
