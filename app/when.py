"""Days and delivery slots in a customer message (en, hinglish, hi, ta).

Each clause is read on its own. A time that the clause rules out ("I won't be home
tomorrow", "kal mat aana") is reported as ruled out, so it is never read back as a booking.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import get_close_matches


def rx(latin: str = "", native: str = "") -> re.Pattern:
    # \b is unreliable around Indic vowel signs, so native terms match as substrings.
    return re.compile("|".join(p for p in (rf"\b(?:{latin})\b" if latin else "", native) if p), re.I)


# ---- days ----
MONTHS = [("jan(?:uary)?", "जनवरी|ஜனவரி"), ("feb(?:ruary)?", "फ़?रवरी|பிப்ரவரி"), ("mar(?:ch)?", "मार्च|மார்ச்"),
          ("apr(?:il)?", "अप्रैल|ஏப்ரல்"), ("may", "मई|மே(?= |$)"), ("june?", "जून|ஜூன்"), ("july?", "जुलाई|ஜூலை"),
          ("aug(?:ust)?", "अगस्त|ஆகஸ்ட்"), ("sept?(?:ember)?", "सितंबर|செப்டம்பர்"), ("oct(?:ober)?", "अक्टूबर|அக்டோபர்"),
          ("nov(?:ember)?", "नवंबर|நவம்பர்"), ("dec(?:ember)?", "दिसंबर|दिसम्बर|டிசம்பர்")]
WEEKDAYS = [rx(l, n) for l, n in [
    ("monday|mon|som[vw]a+r|thinga[lt]\\w*", "सोमवार|திங்கள்|திங்கட்"), ("tuesday|tues?|mangal[vw]a+r|sevvai", "मंगलवार|செவ்வாய்"),
    ("wednesday|weds?|budh?[vw]a+r|[bp]u(?:dh?|th)an", "बुधवार|புதன்"), ("thursday|thu(?:rs?)?|guru[vw]a+r|brihaspati[vw]a+r|vi?y[ai]+zha[nm]\\w*", "गुरुवार|गुरूवार|बृहस्पतिवार|வியாழ"),
    ("friday|fri|shukra?[vw]a+r|velli", "शुक्रवार|வெள்ளி"), ("saturday|shani[vw]a+r|sani", "शनिवार|சனி"),
    ("sunday|ravi[vw]a+r|it[vw]a+r|nya+yiru", "रविवार|इतवार|ஞாயிற்று|ஞாயிறு")]]
# "mangal ko", "som shaam": the short names, only where the next word shows a day is meant.
SHORT = ["som|सोम", "mangal|मंगल", "budh|बुध", "guru|गुरु", "shukra?|शुक्र", "shani|शनि", "ravi|रवि"]
COUNT = {w: n for n, words in enumerate(("one ek एक ஒரு", "two do दो இரண்டு ரெண்டு", "three teen तीन மூன்று மூணு"), 1) for w in words.split()}
N = rf"(\d|{'|'.join(COUNT)})"
MONTH = "|".join(f"(?P<m{i}>{l}|{n})" for i, (l, n) in enumerate(MONTHS, 1))
ORDINAL = r"(\d{1,2})(?:st|nd|rd|th)?"
# What may follow "29th" or "at 12" when it is a time and not a street ("at 12 Gandhi Street").
PLAIN = re.compile(r"\W*(?:$|(?:ko|on|in|at|is|or|and|if|by|for|to|i|we|my|me|mein|ke|tak|please|pls|works?|would|will|after|between|around|before|sharp|only|"
                   r"tomorrow|today|kal|aaj|parso|aana|aao|come|deliver|send|bhej\w*|morning|afternoon|noon|evening|night|subah|dopahar|shaa?m|thanks|sir|bhai)\b|(?:को|में|के|तक|सुबह|शाम|दोपहर|காலை|மாலை|மதியம்))", re.I)
NOT_DATE = re.compile(r"\s+(?:cross|main|floor|street|block|road|phase|lane|avenue|sector|stage|gate|time|attempt|day|one)\b", re.I)


def on(today: date, day: int, month: int | None = None) -> date | None:
    """The next such date. One already past this month means next month's."""
    ahead = (today + timedelta(i) for i in range(366))
    return next((d for d in ahead if d.day == day and month in (None, d.month)), None)


def _month(m: re.Match) -> int: return next(int(k[1:]) for k, v in m.groupdict().items() if v)
def _is_date(m: re.Match) -> bool:
    """"30th morning" and "the 31st instead" are dates; "3rd Cross" and "2nd floor" are not."""
    return bool(PLAIN.match(m.string, m.end()) or re.search(r"\b(?:the|on|by)\s*$", m.string[:m.start()], re.I) and not NOT_DATE.match(m.string, m.end()))
def _soon(d: date | None, today: date) -> date | None: return d if d and (d - today).days <= 31 else None


# (pattern, how to read it). The first match wins its words, so "day after tomorrow" is not also "tomorrow".
DAYS = [
    (re.compile(r"\b\d{4}-(\d{1,2})-(\d{1,2})\b"), lambda m, t: on(t, int(m[2]), int(m[1]))),
    (re.compile(r"\b(\d{1,2})(?:/(\d{1,2})(?:/\d{2,4})?|[.-](\d{1,2})[.-]\d{2,4})\b"),
     lambda m, t: _soon(on(t, int(m[1]), int(m[2] or m[3])), t) if PLAIN.match(m.string, m.end()) else None),
    (re.compile(rf"\b{ORDINAL}\s*(?:of\s+)?(?:{MONTH})(?!\w)", re.I), lambda m, t: on(t, int(m[1]), _month(m))),
    (re.compile(rf"(?<!\w)(?:{MONTH})\s+{ORDINAL}\b", re.I), lambda m, t: on(t, int(m[m.lastindex]), _month(m))),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.I), lambda m, t: on(t, int(m[1])) if _is_date(m) else None),
    (re.compile(r"\b(1[3-9]|2\d|3[01])(?=\s+(?:morning|afternoon|evening|night|subah|dopahar|shaa?m)\b)", re.I), lambda m, t: on(t, int(m[1]))),    # "31 morning"; "5 evening" is an hour
    (re.compile(r"\b(\d{1,2})\s*(?:tare+kh|tarikh|ko\b|तारीख|को)", re.I), lambda m, t: on(t, int(m[1]))),
    (re.compile(rf"\b(?:in|after)\s+{N}\s*(?:days?|din)\b|(?<!\w){N}\s*(?:days?|din|दिन|நாள்)\w*\s*(?:baad|later|bad|बाद|கழித்து)", re.I),
     lambda m, t: t + timedelta(COUNT.get((m[1] or m[2]).lower()) or int(m[1] or m[2]))),
    (rx(r"parson? ke baad", r"परसों के बाद"), lambda m, t: t + timedelta(3)),
    (rx(r"after tomorrow|kal ke baad", r"(?<!\S)कल के बाद"), lambda m, t: t + timedelta(2)),
    *((re.compile(rf"\bafter (?:{p.pattern})|(?:{p.pattern}) (?:ke baad\b|के बाद)", re.I), lambda m, t, i=i: t + timedelta((i - t.weekday()) % 7 + 1)) for i, p in enumerate(WEEKDAYS)),
    (rx(r"next week|agle hafte|agle week", r"अगले हफ्ते|अगले हफ़्ते|अगले सप्ताह|அடுத்த வாரம்"), lambda m, t: t + timedelta(7)),
    (rx(r"day after(?: tomorrow| tmrw)?|parson?|na+lai(?:k+u)? ma?ru ?na+l", r"परसों|நாளை மறுநாள்|நாளை மறுதினம்|நாளன்னைக்கு|நாளைக்கு மறுநாள்"), lambda m, t: t + timedelta(2)),
    (rx(r"tomorrow|tomm?or+ow?|tmrw|tmr|tmw|kal|kl|na+lai(?:k+u)?", r"(?<!\S)कल|நாளை"), lambda m, t: t + timedelta(1)),
    (rx(r"today|tonight|this(?= (?:morning|afternoon|evening|noon)\b)|aaj|inn?a?ik+u|in[dr]+u", r"(?<!\S)आज|இன்று|இன்னைக்கு|இன்னிக்கு"), lambda m, t: t),
    *((re.compile(rf"(?<![\w\u0900-\u097F])(?:{w})(?= (?:(?:ko|subah|dopahar|shaa?m)\b|को|सुबह|दोपहर|शाम))", re.I), lambda m, t, i=i: t + timedelta((i - t.weekday()) % 7)) for i, w in enumerate(SHORT)),
    *((p, lambda m, t, i=i: t + timedelta((i - t.weekday()) % 7)) for i, p in enumerate(WEEKDAYS)),
]

# ---- slots ----
SLOTS = {
    "morning": rx(r"morning|mrng|morn|sub[ae]h|suba?ha?|ka+lai(?:la|yil\w*)?", r"सुबह|सवेरे|காலை"),
    "afternoon": rx(r"afternoon|aftn|noon|lunch|d[ou]pa?he?a?r|mad?t?hiyam", r"दोपहर|மதிய|பிற்பகல்"),
    "evening": rx(r"evening|evng|eve|tonight|night|shaa?m|sham|raat|ma+lai(?:la|yil\w*)?|sa+ya(?:n?ga+|ndh?ira)la?m", r"शाम|(?<!\S)रात|மாலை|இரவு|சாயங்கால|சாயந்திர"),
}
MIDDAY = rx(r"before (?:noon|lunch)|(?:dopahar|lunch) se pe?hle", r"दोपहर से पहले")          # says "noon", means the morning
GREETING = re.compile(r"\bgood (?:morning|afternoon|evening|night)\b", re.I)
AMPM = r"(am|pm|baje|bje|o'?clock|बजे|மணி\w*|mani(?:k+u)?)"
CLOCK = re.compile(rf"(?:\b(at|after|around|between|from|by|before)\s+)?(?<![\d/])(\d{{1,2}})(?:[:.]\d\d)?\s*{AMPM}?"
                   rf"(?:\s*(?:-|to|and|se)\s*\d{{1,2}}(?:[:.]\d\d)?\s*{AMPM}?)?(?![\w/])", re.I)


def _clock(m: re.Match) -> str | None:
    word, hour = (m[3] or m[4] or "").lower(), int(m[2])
    if not word and not (m[1] and PLAIN.match(m.string, m.end())): return None      # a bare number is not a time
    if not 1 <= hour <= 23: return None
    if word == "pm" or (word != "am" and hour < 8): hour = hour % 12 + 12           # couriers do not come at 2 am
    return "morning" if hour < 12 else "afternoon" if hour < 16 else "evening"


# ---- what a clause rules out ----
GO = rx(r"come|deliver|send|bring|drop|re-?schedule|aana|aa ?jao|aao|aaiye|aaye|bhej\w*|la+o|lana|de (?:do|dena|jao)|va+(?:ru)?nga\w*|anupp\w*",
        r"आना|आओ|आइए|आएँ|आ जा|भेज|வாங்க|வாருங்|அனுப்பு")
# English says "not" before the time, Hindi and Tamil say it after.
NOT_BEFORE = rx(r"not|cannot|\w+n't|cant|wont|dont|never|nobody|no ?one|except|unavailable|travell?ing|busy|away|leaving|out of (?:station|town|city)|have (?:an? |my )?(?:office|work|meeting|exam|function|wedding)")
# "Away until Tuesday": every day up to it is out, not only Tuesday.
UNTIL, UNTIL_AFTER = re.compile(r"\b(?:until|till?|through|up ?to)\W*(?:the )?$", re.I), re.compile(r"\S*\s*(?:tak\b|तक|வரை|varai)", re.I)
NOT_AFTER = rx(r"nahin?|nahi|nai|nhi|mat|na(?= (?:aana|aao|aaye|bhej))|bahar|illa+|ma+t+[ae]+n\w*|mudiya\w*|ven(?:d)?a+m|\w+a+[dt]h?e+(?:nga|rgal)\w*",
               r"नहीं|नही|(?<!\S)(?:मत|न|ना)(?!\S)|बाहर|வேண்டாம்|வேணாம்|வேணா(?!\w)|ாதீ|இல்லை|இல்ல(?!\w)|மாட்ட|முடியாது|வெளியூர")
NOPE = re.compile(r"\W*(?:nahin?|nahi|nai|nhi|illa|नहीं|இல்லை)\W+(?:(?:yaa?r|bhai\w*|bhaiya|ji|sir|madam|are+y?|na|please|anna|यार|भाई|भैया|जी|सर|अरे|சார்|அண்ணா)\W+)*$", re.I)
# Sounds negative, but rules no time out: "can't you come today?", "don't cancel", "not before 5".
HARMLESS = rx(r"(?:can|won|could)'?t you|why (?:can|don)'?t|(?:don'?t|do not|never|not) (?:want to |\w+ )?(?:cancel|return|stop|worry|forget|refuse|band)|didn'?t (?:cancel|return|refuse)|"
              r"right away|not only|not (?:\w+ ){0,3}?(?=before|until|till)|or not|ya nahin?|band mat|cancel mat|wapa?s mat|mat (?:cancel|band|bhoo?l\w*)|no problem", r"या नहीं|रद्द मत|वापस मत|बंद मत")
THERE = rx(r"home|available|possible|around|there|free|ghar|ho pa\w+|hoga|hunga|rahunga|rahenge", r"घर|हो पा|रहूँगा|रहूंगा|होगा|வீட்ட|வீட்ல")
PAST = rx(r"tha|thi|was|were|missed|came|aaye|aaya", r"था|थी|थे|வந்த|இல்லாமல்")
GLUE = re.compile(r"\W*(?:(?:in|on|at|the|by|for|around|itself|only|hi|ko|ki|ke|ka|me|mein|time|को|की|के|में|(?P<or>or|and|ya|aur|nor|या|और|அல்லது))\W+)*", re.I)
CLAUSE = re.compile(r"[,;।!?\n]+|(?<!\d)\.|\.(?!\d)|\b(?:but|lekin|magar|because|kyunki|since)\b|लेकिन|मगर|ஆனால்", re.I)
# "I won't be home tomorrow come on 29th": a new request starts at the verb, unless it is "don't come" or "to come".
NEW_REQUEST = re.compile(r"(\S+)\s+((?:please |then |so |just )?(?:come|deliver|send|bring|try|schedule)\b)", re.I)
ATTACHED = re.compile(r"not|cannot|\w+n'?t|never|ever|even|to|can|could|will|would|you|he|they|please|then|so|just|bhi", re.I)
VOCABULARY = ["tomorrow", "morning", "afternoon", "evening", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


@dataclass
class Time:
    start: int
    end: int
    days: list[date] = field(default_factory=list)
    slots: list[str] = field(default_factory=list)


@dataclass
class Reading:
    day: date | None = None
    slot: str | None = None
    ruled_out: list[tuple[date | None, str | None]] = field(default_factory=list)
    rest: str = ""        # the message without its times, so "kal nahi chahiye" is not read as a refusal


def _fix_typos(text: str) -> str:
    def fix(m):
        w = m[0].lower()
        return m[0] if w in VOCABULARY else next(iter(get_close_matches(w, VOCABULARY, 1, 0.85)), m[0])
    return re.sub(r"[a-z]{5,}", fix, text, flags=re.I)


def find(clause: str, today: date) -> list[Time]:
    """Every time in the clause, with neighbours joined: "tomorrow" + "evening" is one time."""
    hits, left = [], GREETING.sub(lambda m: " " * len(m[0]), clause)
    for slot, pattern in SLOTS.items():
        hits += [Time(m.start(), m.end(), slots=[slot]) for m in pattern.finditer(left)]
    for pattern, read in DAYS:
        for m in list(pattern.finditer(left)):
            if day := read(m, today):
                hits.append(Time(m.start(), m.end(), days=[day]))
                left = left[:m.start()] + " " * len(m[0]) + left[m.end():]
    hits += [Time(m.start(), m.end(), slots=[s]) for m in CLOCK.finditer(left) if (s := _clock(m))]
    joined: list[Time] = []
    for t in sorted(hits, key=lambda t: t.start):
        last = joined[-1] if joined else None
        gap = GLUE.fullmatch(clause, last.end, t.start) if last and t.start >= last.end else None
        overlaps = last and t.start < last.end                      # "tonight" is a day and a slot
        adds = last and not (t.days and last.days and t.days != last.days) and not (t.slots and last.slots and t.slots != last.slots)
        if overlaps or (gap and (adds or gap["or"])):
            last.end = max(last.end, t.end); last.days += t.days; last.slots += t.slots
        else: joined.append(t)
    return joined


def _ruled_out(clause: str, times: list[Time]) -> tuple[list[Time], list[re.Match]]:
    out, used = [], []
    plain = HARMLESS.sub(lambda m: " " * len(m[0]), clause)
    for pattern in (NOT_BEFORE, NOT_AFTER):
        for m in pattern.finditer(plain):
            before = next((t for t in reversed(times) if t.end <= m.start()), None)
            after = next((t for t in times if t.start >= m.end()), None)
            touching = after and GLUE.fullmatch(clause, m.end(), after.start)
            if pattern is NOT_BEFORE: hit = [after] if touching else [t for t in (before, after) if t]   # unclear which: drop both and ask
            elif before: hit = [before]
            elif after and NOPE.match(clause[:after.start]): hit = []            # "nahi yaar, parso shaam" answers us
            else: hit = [after] if after and not GO.search(clause, after.end) else []
            if hit: out += hit; used.append(m)
    return out, used


def split(text: str) -> list[str]:
    text = NEW_REQUEST.sub(lambda m: m[0] if ATTACHED.fullmatch(m[1]) else f"{m[1]} , {m[2]}", text)
    return [c for c in CLAUSE.split(text) if c.strip()]


def read(text: str, today: date) -> Reading:
    r, slots, rest = Reading(), [], []
    for clause in split(MIDDAY.sub("morning", _fix_typos(text))):
        times = find(clause, today)
        if past := PAST.search(clause):          # "kal ghar pe nahi tha": yesterday, unless a request follows
            times = [t for t in times if t.start >= past.end() and GO.search(clause, past.end())]
        out, used = _ruled_out(clause, times)
        r.ruled_out += [(next(iter(t.days), None), next(iter(t.slots), None)) for t in out]
        r.ruled_out += [(today + timedelta(n), None) for t in out if t.days and (UNTIL.search(clause[:t.start]) or UNTIL_AFTER.match(clause, t.end)) for n in range((t.days[0] - today).days)]
        if not times and not past and (r.day or slots) and THERE.search(clause) and (NOT_BEFORE.search(clause) or NOT_AFTER.search(clause)):
            r.ruled_out.append((r.day, next(iter(slots), None))); r.day, slots = None, []     # "tomorrow evening, I'm not home"
        if r.day and any(r.day in t.days and not t.slots for t in out): r.day, slots = None, []      # "Monday? No wait, Monday I have office"
        kept = [t for t in times if t not in out]
        day = next((t.days[0] for t in reversed(kept) if t.days), None)
        here = [s for t in kept for s in t.slots]
        if day and r.day: slots = []             # a new day replaces the earlier one and its slot
        r.day, slots = day or r.day, slots + here
        for a, b in [(t.start, t.end) for t in times] + [m.span() for m in used]: clause = clause[:a] + " " * (b - a) + clause[b:]
        rest.append(clause)
    r.slot, r.rest = slots[0] if len(set(slots)) == 1 else None, " , ".join(rest)
    if r.slot and not r.day:                     # "not tomorrow morning, evening": the day still stands
        r.day = next((d for d, s in r.ruled_out if d and s and s != r.slot), None)
    return r
