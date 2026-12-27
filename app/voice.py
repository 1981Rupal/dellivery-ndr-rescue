"""One voice call for a customer who does not reply.

A call is a second way into the same chat. A key sends the words a customer would type, so the
read-back, the yes, STOP and the TMS guards all work as they do in the chat. Nothing here can book.

It rings on the customer's chat page, not on a phone line. A phone provider would use the same two
things: `script()` to speak, and `Service.press()` for the key.
"""
import hashlib
import pathlib
import re
from dataclasses import replace
from datetime import date, datetime

from . import agent
from .agent import State
from .replies import SLOT, fmt, say

RING_SECONDS, MAX_UNANSWERED = 45, 3
RECORDED = pathlib.Path(__file__).parent.parent / "static/voice"      # see scripts/record_voice.py
HOURS = range(9, 21)              # IST. Nobody is called at night

# What the call says before each key, and the message that key sends.
WORDS = {
    "welcome": {"en": "Welcome to Dellivery.", "hinglish": "Dellivery mein aapka swagat hai.", "hi": "Dellivery में आपका स्वागत है।", "ta": "Dellivery-க்கு வரவேற்கிறோம்."},
    "hello": {"en": "This is an automated call regarding your {brand} order. We could not deliver it.",
              "hinglish": "Yeh automatic call aapke {brand} order ke baare mein hai. Delivery nahi ho payi.",
              "hi": "यह ऑटोमैटिक कॉल आपके {brand} ऑर्डर के बारे में है। डिलीवरी नहीं हो पाई।",
              "ta": "இது உங்கள் {brand} ஆர்டர் பற்றிய தானியங்கி அழைப்பு. டெலிவரி செய்ய முடியவில்லை."},
    "address": {"en": "We need your full address. Please type it in the chat after this call.",
                "hinglish": "Humein aapka poora address chahiye. Call ke baad chat mein likh dijiye.",
                "hi": "हमें आपका पूरा पता चाहिए। कॉल के बाद चैट में लिख दीजिए।",
                "ta": "உங்கள் முழு முகவரி தேவை. அழைப்புக்குப் பிறகு அரட்டையில் எழுதவும்."},
    "other_time": {"en": "No problem. Which time suits you?", "hinglish": "Koi baat nahi. Kaunsa time theek rahega?",
                   "hi": "कोई बात नहीं। कौन सा समय ठीक रहेगा?", "ta": "பரவாயில்லை. எந்த நேரம் வசதியாக இருக்கும்?"},
    "check_address": {"en": "Please check the new address on your screen.", "hinglish": "Screen par naya address dekh lijiye.",
                      "hi": "स्क्रीन पर नया पता देख लीजिए।", "ta": "திரையில் உள்ள புதிய முகவரியைச் சரிபார்க்கவும்."},
    "press": {"en": "{label}, press {key}.", "hinglish": "{label} {key} dabaiye.", "hi": "{label} {key} दबाइए।", "ta": "{label} {key}-ஐ அழுத்தவும்."},
}
KEYS = {   # key: (label, message)
    "prepaid": {"en": ("To pay online", "I will pay online"), "hinglish": ("Online payment ke liye", "mujhe online payment karna hai"),
                "hi": ("ऑनलाइन भुगतान के लिए", "ऑनलाइन भुगतान करूँगा"), "ta": ("ஆன்லைனில் பணம் செலுத்த", "ஆன்லைனில் பணம் செலுத்துகிறேன்")},
    "rto": {"en": ("To return the order", "please return it"), "hinglish": ("Order wapas karne ke liye", "order wapas kar do"),
            "hi": ("ऑर्डर वापस करने के लिए", "ऑर्डर वापस कर दो"), "ta": ("ஆர்டரைத் திருப்பி அனுப்ப", "ஆர்டரை ரத்து செய்யுங்க")},
    "human": {"en": ("To talk to our team", "I want to talk to a person"), "hinglish": ("Hamari team se baat ke liye", "kisi se baat karni hai"),
              "hi": ("हमारी टीम से बात के लिए", "किसी से बात करनी है"), "ta": ("எங்கள் குழுவுடன் பேச", "ஆளிடம் பேச வேண்டும்")},
    "stop": {"en": ("To stop all messages and calls", "STOP"), "hinglish": ("Message aur call band karne ke liye", "STOP"),
             "hi": ("संदेश और कॉल बंद करने के लिए", "STOP"), "ta": ("செய்திகளையும் அழைப்புகளையும் நிறுத்த", "STOP")},
    "yes": {"en": ("To confirm", "yes"), "hinglish": ("Confirm karne ke liye", "haan"), "hi": ("पुष्टि करने के लिए", "हाँ"), "ta": ("உறுதிப்படுத்த", "ஆம்")},
    "no": {"en": ("To change it", "no"), "hinglish": ("Badalne ke liye", "nahi"), "hi": ("बदलने के लिए", "नहीं"), "ta": ("மாற்ற", "இல்லை")},
    "slot": {"en": "For {day}, {slot}", "hinglish": "{day}, {slot} ke liye", "hi": "{day}, {slot} के लिए", "ta": "{day}, {slot} டெலிவரிக்கு"},
}
DAYS = {"en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday", "hi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार",
        "ta": "திங்கட்கிழமை செவ்வாய்க்கிழமை புதன்கிழமை வியாழக்கிழமை வெள்ளிக்கிழமை சனிக்கிழமை ஞாயிற்றுக்கிழமை"}
MONTHS = {"en": "January February March April May June July August September October November December",
          "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
          "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்"}
SHORT_DAY, SHORT_MONTH = "Mon Tue Wed Thu Fri Sat Sun".split(), "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def aloud(text: str, lang: str) -> str:
    """"Tue 29 Dec" in full, in the language of the voice. Recordings say only the weekday: four days ahead, that is enough."""
    if (RECORDED / lang).is_dir(): return re.sub(rf"({'|'.join(SHORT_DAY)}) \d+ (?:{'|'.join(SHORT_MONTH)})", lambda m: DAYS[lang].split()[SHORT_DAY.index(m[1])], text)
    return re.sub(rf"({'|'.join(SHORT_DAY)}) (\d+) ({'|'.join(SHORT_MONTH)})",
                  lambda m: f"{DAYS[lang].split()[SHORT_DAY.index(m[1])]} {m[2]} {MONTHS[lang].split()[SHORT_MONTH.index(m[3])]}", text)


def _times(s: State, now: datetime) -> list[tuple[date, str]]:
    """The next free day, morning or evening. If they turned a time down: the rest of that day, then the next one."""
    free = agent.free_days(s, now); days = [d for d in free if d > now.date()] or [d for d in agent.valid_days(now) if d > now.date()]
    if not _turned_down(s): return [(days[0], "morning"), (days[0], "evening")]
    day = date.fromisoformat(s.draft["day"])
    after = next((d for d in days if d > day), days[0])
    same = [(day, x) for x in agent.open_slots(day, now) if x != s.draft["slot"]] if day in free else []
    return same + ([(after, "morning"), (after, "evening")] if after != day else [])


def _turned_down(s: State) -> bool:
    return s.stage == "open" and s.proposal == "reattempt" and {"day", "slot"} <= s.draft.keys()


def _question(s: State, ndr: dict, now: datetime, lang: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """What to say, and for each key its label and the message it sends."""
    key = lambda name: KEYS[name][lang]
    if s.stage == "confirm": return agent.readback(replace(s, language=lang)), {"1": key("yes"), "2": key("no"), "9": key("stop")}
    booked = {"reattempt", "rto"} & {*s.written}
    if booked and (s.recall or s.stage == "open"):              # a call about a settled delivery: a booked slot is moved by a person
        text = say("status_rto", lang) if "rto" in s.written else say("status_booked", lang, day=fmt(date.fromisoformat(s.draft["day"])), slot=SLOT[s.draft["slot"]][lang])
        if s.recall and (s.proposal != "rto" or "rto" in s.written): text = WORDS["welcome"][lang] + " " + text      # not again after "return it?" "no"
        cancel = {"4": key("rto")} if "rto" in s.allowed and s.outcome in ("reattempt", "address_update") else {}
        return text, cancel | {"5": key("human"), "9": key("stop")}
    slot_due = s.outcome in ("address_update", "prepaid") and "reattempt" not in s.written and "reattempt" in s.allowed
    if s.stage == "closed" and s.outcome != "no_reply" and not slot_due:
        if s.outcome in ("reattempt", "address_update", "prepaid", "rto") and not s.last_agent.startswith(say("handoff", s.language)):
            return agent.confirmation(s.outcome, {**s.draft, "date": s.draft.get("day")}, lang), {}
        return say({"opt_out": "opted_out", "abuse": "close_politely"}.get(s.outcome, "handoff"), lang), {}
    keys, fixed = {}, next((w for w in reversed(s.written) if w in ("address_update", "prepaid")), None)
    text = agent.confirmation(fixed, s.draft, lang) if fixed else WORDS["welcome"][lang] + " " + WORDS["hello"][lang].format(brand=ndr["brand"])
    if ndr["reason_code"] == "ADDRESS_ISSUE" and "address_update" not in s.written: text += " " + WORDS["address"][lang]
    elif "reattempt" in s.allowed:
        for k, (day, slot) in enumerate(_times(s, now), 1):
            keys[str(k)] = (KEYS["slot"][lang].format(day=fmt(day), slot=SLOT[slot][lang]), f"{fmt(day)} {SLOT[slot][lang]}")
        if _turned_down(s): return WORDS["other_time"][lang], keys | {"5": key("human"), "9": key("stop")}
        if "prepaid" in s.allowed and not fixed: keys["3"] = key("prepaid")
    if "rto" in s.allowed and not fixed: keys["4"] = key("rto")
    return text, keys | {"5": key("human"), "9": key("stop")}


def script(s: State, ndr: dict, now: datetime) -> dict:
    """The screen is in the customer's own language. The voice speaks Hindi for Hinglish, because it cannot read
    Hindi in Latin letters, and never an address: a browser's voice may send its text to another company."""
    text, keys = _question(s, ndr, now, s.language)
    lang = "hi" if s.language == "hinglish" else s.language
    spoken, spoken_keys = _question(s, ndr, now, lang)
    if s.stage == "confirm" and s.proposal == "address_update": spoken = WORDS["check_address"][lang]
    if (RECORDED / lang).is_dir(): spoken = spoken.replace(f" {ndr['brand']} ", " ")      # one recording for every brand
    spoken = [*re.split(r"(?<=[.?।]) ", spoken), *(WORDS["press"][lang].format(label=label, key=k) for k, (label, _) in spoken_keys.items())]
    return {"text": text, "keys": {k: label for k, (label, _) in keys.items()}, "speak": (lines := [aloud(x, lang) for x in spoken]), "audio": recordings(lines, lang), "voice": lang}


def clip(line: str) -> str: return hashlib.sha256(line.encode()).hexdigest()[:12] + ".mp3"


def recordings(lines: list[str], lang: str) -> list[str]:
    """Most laptops have no Tamil voice, so its sentences are recorded. Empty if one is missing: then the device speaks."""
    files = [f"{lang}/{clip(x)}" for x in lines]
    return [f"/static/voice/{f}" for f in files] if all((RECORDED / f).is_file() for f in files) else []


def message(s: State, ndr: dict, now: datetime, key: str) -> str | None:
    return _question(s, ndr, now, s.language)[1].get(key, (None, None))[1]
