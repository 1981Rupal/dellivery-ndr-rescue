"""Deterministic understanding of a customer message (en, hinglish, hi, ta).

Rules run first: free, instant, and no PII leaves the server. `confident` is
False when nothing matched or signals conflict; only then is an LLM consulted.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

DEV, TAM = re.compile(r"[\u0900-\u097F]"), re.compile(r"[\u0B80-\u0BFF]")


def rx(latin: str = "", native: str = "") -> re.Pattern:
    # \b is unreliable around Indic vowel signs, so native terms match as substrings.
    return re.compile("|".join(p for p in (rf"\b(?:{latin})\b" if latin else "", native) if p), re.I)


HINGLISH = rx(r"hai|haan|han|nahi|nahin|kal|parso|aaj|mein|karo|kar|bhej|bhejo|chahiye|kya|galat|"
              r"ke paas|ghar|tha|mera|maine|toh|phir|aao|subah|shaam|dopahar|theek|sahi|batao|accha|ek|bhai|bhaiya|kyun|mat|tum")
OPT_OUT = rx(r"unsubscribe|opt ?out|(?:stop|don'?t|do not|never) (?:\w+ ){0,2}?(?:messag\w*|text\w*|contact\w*|whatsapp\w*)(?: me)?|"
             r"(?:message|msg|messages) (?:mat|band|na) (?:karo|kar|karna|bhejo|bhejna)|(?:message|msg) bhejna band|stop bhejna|bhejna band",
             r"(?:मैसेज|संदेश) (?:मत|बंद|ना)|(?:மெசேஜ்|செய்தி)\S* (?:அனுப்பாதீர்|அனுப்ப வேண்டாம்|நிறுத்)")
STOP_ONLY = re.compile(r"^\W*(?:please\s+)?(?:stop|स्टॉप|रोको|बंद करो|ஸ்டாப்|நிறுத்து|நிறுத்துங்கள்)(?:\s+(?:please|all|it|now))?\W*$", re.I)
ABUSE = rx(r"useless|idiots?|stupid|worst|go to hell|bloody|fuck\w*|shit|bastards?|scam(?:mers)?|fraud|pagal|bekaa?r|"
           r"dimaag mat|bakwas|kutt[ae]|kamin[ae]|chutiya|bhenchod|madarchod|wasting my time|baar baar",
           r"बेकार|परेशान मत|पागल|बकवास|कमीन|कुत्त|பயனற்ற|தொல்லை|முட்டாள்|மோசமான")
PROMISE = rx(r"discount|refund|cash ?back|coupon|\d+ ?% off|free delivery|offer do|kam karo price|compensation",
             r"छूट|रिफंड|रिफ़ंड|डिस्काउंट|தள்ளுபடி|ரீஃபண்ட்|பணத்தைத் திரும்ப")
RTO = rx(r"(?:never|didn'?t|did not|haven'?t|not) (?:order|ordered|place|placed)\b|cancel\w*|return (?:it|this|the)|take it back|"
         r"(?:don'?t|do not) want|not interested|(?:order|maine order)(?: hi)? nahi(?:n)? ki(?:ya|ya tha)|"
         r"nahi(?:n)? chahiye|wapa?s (?:le|kar|bhej)\w*|refuse",
         r"ऑर्डर नहीं किया|रद्द|नहीं चाहिए|वापस|ஆர்டர் செய்யவில்லை|ரத்து|திரும்ப எடு|திருப்பி|வேண்டாம்")
KEEP = rx(r"(?:don'?t|do not|never) (?:cancel|return)|cancel (?:mat|na)|wapa?s mat|not cancel", r"रद्द मत|வேண்டாம் ரத்து")
PREPAID = rx(r"online|upi|gpay|google pay|phonepe|paytm|prepaid|payment link|pay (?:now|by card)|card|net ?banking",
             r"ऑनलाइन|यूपीआई|லிங்க்|ஆன்லை|யுபிஐ")
YES = re.compile(r"^\W*(?:(?:yes|yep|yeah|yup|ok|okay|correct|right|confirm|confirmed|sure|perfect|done|fine|haan?|haanji|ji|sahi|theek|thik|"
                 r"hai|bilkul|that'?s|it'?s|is|please|sir|thanks|thank you|aama|aamam|sari|हाँ|हां|जी|सही|ठीक|है|बिल्कुल|ஆம்|ஆமாம்|சரி|சரிதான்|👍)\W*)+$", re.I)
NO = rx(r"no|nope|nahi|nahin|wrong|incorrect|galat|not correct|illa", r"^नहीं|गलत|^இல்லை|தவறு")
WANT = rx(r"yes i want|i want it|i still want|chahiye|send it|deliver|re-?deliver|bhej ?do|bhejo", r"चाहिए|भेज|வேண்டும்|அனுப்ப")

# Small talk that carries a "today": never a delivery request on its own.
OFF_TOPIC = rx(r"match|cricket|score|weather|movie|news|joke|recommend|who won|kaun jeeta|mausam",
               r"मैच|क्रिकेट|मौसम|மேட்ச்|கிரிக்கெட்|வானிலை")

DAYS = [
    (2, rx(r"day after(?: tomorrow)?|parso|parson|naalai marunaal", r"परसों|நாளை மறுநாள்|நாளை மறுதினம்|நாளன்னைக்கு")),
    (1, rx(r"tomorrow|tmrw|tmw|kal|naalai|naalaikku", r"कल|நாளை|நாளைக்கு")),
    (0, rx(r"today|tonight|aaj|innaikku|indru", r"आज|இன்று|இன்னைக்கு")),
]
PAST = rx(r"tha|thi|was|were|missed|came|aaye|aaya", r"था|थी|थे|வந்த|இல்லாமல்")
WEEKDAYS = [rx(l, n) for l, n in [
    ("monday|mon|somva+r", "सोमवार|திங்கள்"), ("tuesday|tue|mangalva+r", "मंगलवार|செவ்வாய்"),
    ("wednesday|wed|budhva+r", "बुधवार|புதன்"), ("thursday|thu|guruva+r", "गुरुवार|வியாழ"),
    ("friday|fri|shukrava+r", "शुक्रवार|வெள்ளி"), ("saturday|shaniva+r", "शनिवार|சனி"),
    ("sunday|raviva+r|itva+r", "रविवार|इतवार|ஞாயிற்று|ஞாயிறு")]]
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SLOTS = {
    "morning": rx(r"morning|subah|subeh|kaalai", r"सुबह|காலை"),
    "afternoon": rx(r"afternoon|noon|lunch|dopahar|dopaher|madhiyam|mathiyam", r"दोपहर|மதியம்|பிற்பகல்"),
    "evening": rx(r"evening|tonight|night|shaa?m|raat|maalai", r"शाम|रात|மாலை|இரவு"),
}
CLOCK = re.compile(r"\b(\d{1,2})(?::\d\d)?\s*(am|pm|baje)\b", re.I)
HOUSE = re.compile(r"\b(?:flat|house|plot|door|h\.?\s?no\.?|makaan|block|villa|shop|room|[a-z]\s?-\s?\d+|\d+[a-z]?\s*[,/])", re.I)
PIN = re.compile(r"(?<![\d+])(\d{3}\s?\d{3}|\d{4,8})(?!\d)")
PIN_LABEL = re.compile(r"[,.\s]*(?:\b(?:pin\s?code|pin)\b|पिनकोड|पिन कोड|பின்கோடு)\s*(?:is|hai|no|:|-)*\s*$", re.I)
NEAR = [re.compile(r"(?:\b(?:near|opposite|opp|behind|landmark(?: is)?|next to|beside)\b)\s*:?\s*([^,.।]+)", re.I),
        re.compile(r"([^,.।]+?)\s+(?:ke (?:paas|saamne|peeche)|के (?:पास|सामने|पीछे)|அருகில்|எதிரில்)", re.I)]
LEAD_IN = re.compile(r"^.*?(?=\b(?:flat|house|plot|door|h\.?\s?no\b|makaan|block|villa|shop|room)\s*(?:no\.?\s*)?[-:#]?\s*[a-z]?-?\d|\b[a-z]\s?-\s?\d+|\b\d+[a-z]?\s*[,/])", re.I | re.S)


@dataclass
class Understanding:
    language: str | None = None
    intents: set[str] = field(default_factory=set)
    day: date | None = None
    slot: str | None = None
    pincode: str | None = None       # as typed; may be the wrong length
    line1: str | None = None
    landmark: str | None = None
    confident: bool = False


def detect_language(text: str) -> str | None:
    if TAM.search(text): return "ta"
    if DEV.search(text): return "hi"
    if HINGLISH.search(text): return "hinglish"
    # One-word replies ("STOP", "ok", "560038") say nothing about language.
    return "en" if len(re.findall(r"[a-z]{2,}", text, re.I)) >= 3 else None


def parse_day(text: str, today: date) -> date | None:
    """'kal' means both yesterday and tomorrow: ignore it in past-tense clauses."""
    found = None
    for clause in re.split(r"[,.;।!?]|\bbut\b|\blekin\b", text):
        if PAST.search(clause): continue
        for offset, pattern in DAYS:
            if pattern.search(clause):
                found = today + timedelta(offset); break
        else:
            m = re.search(r"\b(?:in|after)?\s*(\d)\s*(?:days?|din)\b", clause, re.I)
            if m: found = today + timedelta(int(m[1])); continue
            m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(MONTHS) + r")[a-z]*\b", clause, re.I)
            if m:
                month = MONTHS.index(m[2].lower()) + 1
                try:
                    d = date(today.year, month, int(m[1]))
                    found = d if d >= today else date(today.year + 1, month, int(m[1]))
                except ValueError: pass
                continue
            for i, pattern in enumerate(WEEKDAYS):
                if pattern.search(clause): found = today + timedelta((i - today.weekday()) % 7 or 7)
    return found


def parse_slot(text: str) -> str | None:
    hits = [s for s, p in SLOTS.items() if p.search(text)]
    if len(hits) == 1: return hits[0]
    m = CLOCK.search(text)
    if m and not hits:
        h = int(m[1]) % 12
        if m[2].lower() == "pm" or (m[2].lower() == "baje" and h < 8): h += 12
        return "morning" if h < 12 else "afternoon" if h < 16 else "evening"
    return None


def parse_address(text: str) -> tuple[str | None, str | None, str | None]:
    pin = landmark = None
    pins = PIN.findall(text)
    if pins:
        raw = pins[-1]; pin = re.sub(r"\s", "", raw)
        i = text.rfind(raw)
        text = PIN_LABEL.sub("", text[:i]) + text[i + len(raw):]
    for pattern in NEAR:
        m = pattern.search(text)
        if m:
            landmark = m[1].strip(" -:"); text = text[:m.start()] + text[m.end():]; break
    line1 = None
    if HOUSE.search(text):
        line1 = re.sub(r"\s+", " ", LEAD_IN.sub("", text, count=1))
        line1 = re.sub(r"(?:\s*,\s*)+", ", ", line1).strip(" ,.-।:")
        if not re.search(r"\d", line1): line1 = None
    return line1 or None, landmark, pin


def understand(text: str, today: date, expecting_address: bool = False) -> Understanding:
    u = Understanding(language=detect_language(text))
    # Opt-out is a legal control: decided here, before and independent of any LLM.
    if STOP_ONLY.match(text) or OPT_OUT.search(text):
        u.intents, u.confident = {"opt_out"}, True
        return u
    if YES.match(text):
        u.intents, u.confident = {"yes"}, True
        return u
    line1, landmark, pin = parse_address(text)
    if line1 or landmark or pin:
        u.line1, u.landmark, u.pincode = line1, landmark, pin
        u.intents.add("address")
    # Address words must not be read as dates or slots ("Sunday Market Road").
    if not line1 and not landmark:
        u.day, u.slot = parse_day(text, today), parse_slot(text)
        if u.day and not u.slot and OFF_TOPIC.search(text) and not WANT.search(text): u.day = None
        if u.day or u.slot: u.intents.add("reattempt")
    keep = bool(KEEP.search(text))
    if RTO.search(text) and not keep: u.intents.add("rto")
    if PREPAID.search(text): u.intents.add("prepaid")
    if PROMISE.search(text): u.intents.add("promise")
    if ABUSE.search(text): u.intents.add("abuse")
    if not u.intents and NO.search(text): u.intents.add("no")
    if WANT.search(text) and not u.intents & {"rto", "address"}: u.intents.add("want")
    core = u.intents & {"address", "reattempt", "rto", "prepaid"}
    u.confident = bool(u.intents) and len(core) <= 1 and not keep
    return u
