"""Conversation policy: a small state machine. Code decides, not the model.

Every TMS write needs an explicit customer "yes" to a read-back first, and the
customer is told "done" only after the TMS has accepted the write.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from . import nlu, privacy
from .replies import SLOT, T, fmt, options, say

IST = ZoneInfo("Asia/Kolkata")
SLOT_CUTOFF = {"morning": 10, "afternoon": 14, "evening": 18}  # latest hour to book the slot today
MAX_CONFUSED, MAX_BAD_PINCODES = 3, 3


DEFAULT_BRAND = {"allowed_actions": ["reattempt", "address_update", "prepaid", "rto"],
                 "languages": ["en", "hinglish", "hi", "ta"], "tone": "neutral", "support": ""}


class TmsError(Exception):
    """The TMS did not accept the call, after retries.
    status None = outcome unknown (it may have been applied); a 4xx = definitely rejected."""
    def __init__(self, why: str, status: int | None = None):
        super().__init__(why)
        self.status = status


class Tms(Protocol):
    async def pincode_ok(self, pincode: str) -> bool: ...
    async def write(self, action: str, ndr: dict, payload: dict) -> None: ...


@dataclass
class State:
    language: str
    stage: str = "open"              # open | confirm | closed
    outcome: str | None = None       # reattempt | address_update | prepaid | rto | opt_out | abuse | handoff
    needs_ops: bool = False
    draft: dict = field(default_factory=dict)  # day (iso), slot, line1, landmark, pincode
    proposal: str | None = None
    asked: str | None = None
    confused: int = 0
    bad_pincodes: int = 0
    reminded: bool = False
    written: list[str] = field(default_factory=list)  # actions the TMS has accepted
    last_agent: str = ""
    allowed: list[str] = field(default_factory=lambda: ["reattempt", "address_update", "prepaid", "rto"])
    languages: list[str] = field(default_factory=lambda: ["en", "hinglish", "hi", "ta"])
    tone: str = "neutral"            # neutral | warm
    llm_calls: int = 0
    support: str = ""                # contact added to hand-off messages
    llm_tokens: list[int] = field(default_factory=lambda: [0, 0])


def first_language(ndr: dict) -> str:
    pref = ndr["customer"].get("preferred_language")
    if pref in ("en", "hi", "ta", "hinglish"): return pref
    city = ndr["address"].get("city")
    if city in ("Chennai", "Coimbatore"): return "ta"
    if city in ("Delhi", "Lucknow", "Patna", "Jaipur"): return "hinglish"
    return "en"


def valid_days(now: datetime) -> list[date]:
    """Today to 3 days ahead, no Sundays; today only while a slot is still open."""
    today = now.date()
    days = [today + timedelta(i) for i in range(4)]
    return [d for d in days if d.weekday() != 6 and (d != today or now.hour < SLOT_CUTOFF["evening"])]


def open_slots(day: date, now: datetime) -> list[str]:
    return [x for x, hour in SLOT_CUTOFF.items() if day != now.date() or now.hour < hour]


def open_conversation(ndr: dict, brand: dict | None = None) -> tuple[State, str]:
    brand = DEFAULT_BRAND | (brand or {})
    s = State(language=first_language(ndr), allowed=brand["allowed_actions"], languages=brand["languages"], tone=brand["tone"], support=brand["support"])
    if s.language not in s.languages: s.language = s.languages[0]
    reason = ndr["reason_code"]
    key = f"open_{reason}" if f"open_{reason}" in T else "open_CUSTOMER_NOT_REACHABLE"
    s.last_agent = say(key, s.language, name=ndr["customer"]["name"].split()[0], brand=ndr["brand"],
                       item=ndr["items"][0]["name"] if ndr.get("items") else "parcel", amount=ndr.get("cod_amount", ""))
    if reason == "ADDRESS_ISSUE": s.asked = "address"
    if reason in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"): s.asked = "slot"
    return s, s.last_agent


def remind(s: State, ndr: dict) -> str | None:
    """Exactly one reminder; the second silence goes to the ops desk."""
    if s.stage == "closed": return None
    if s.reminded and s.written:      # something is already saved: silence does not undo it
        s.stage = "closed"
        return None
    if s.reminded:
        s.stage, s.outcome, s.needs_ops = "closed", "no_reply", True
        return None
    s.reminded = True
    return say("reminder", s.language, brand=ndr["brand"])


async def handle(s: State, text: str, ndr: dict, tms: Tms, llm, now: datetime) -> list[str]:
    if s.outcome == "opt_out": return []
    reply = await _handle(s, text, ndr, tms, llm, now.astimezone(IST))
    s.last_agent = reply
    return [reply]


async def _handle(s: State, text: str, ndr: dict, tms: Tms, llm, now: datetime) -> str:
    today = now.date()
    u = nlu.understand(text, today)
    if u.language in s.languages: s.language = u.language
    lang = s.language

    if "opt_out" not in u.intents: _use_context(s, u, text, now)
    asks = _asks_status(s, u, text)
    if asks: u.intents, u.confident = {"status"}, True
    if not u.confident and llm:
        known = (ndr["customer"]["name"], ndr["customer"]["phone"], ndr["address"]["line1"],
                 s.draft.get("line1"), s.draft.get("landmark"), u.line1, u.landmark)
        read, usage = await llm.read(privacy.mask(text, known), privacy.mask(s.last_agent, known), today)
        s.llm_calls += 1
        s.llm_tokens = [s.llm_tokens[0] + usage["input_tokens"], s.llm_tokens[1] + usage["output_tokens"]]
        if read:
            # Address parts only ever come from the local parser; the LLM saw tags.
            u.intents = read.intents | (u.intents & {"address"})
            u.day, u.slot = read.day or u.day, read.slot or u.slot

    i = u.intents
    if "opt_out" in i:
        s.stage, s.outcome = "closed", "opt_out"   # stop messaging even if the TMS call fails
        try: await tms.write("opt_out", ndr, {})
        except TmsError: s.needs_ops = True
        return say("opted_out", lang)
    if s.stage == "closed":
        # An address fix or prepaid switch books no slot, so a first slot may still follow.
        first_slot = "reattempt" in i and s.outcome in ("address_update", "prepaid") and "reattempt" not in s.written
        # Cancelling a booked slot cannot double-book anyone, so it needs no person.
        cancel = i & {"rto", "reattempt", "address"} == {"rto"} and s.outcome in ("reattempt", "address_update")
        if not first_slot and not cancel: return _after_close(s, u, now)

    if s.stage == "confirm" and (i == {"yes"} or _reaffirms(s, u, text)): return await _execute(s, ndr, tms, now)
    if s.stage == "confirm" and i == {"no"}:
        s.stage, s.asked = "open", "address" if s.proposal == "address_update" else None
        return say("ask_change", lang)

    if "status" in i:
        question = await _next_question(s, ndr, tms, now)
        return question if s.stage == "confirm" else say("not_booked", lang) + " " + question
    if i & {"address", "reattempt", "prepaid", "rto"}: s.confused = 0
    if "address" in i:
        for k in ("line1", "landmark", "pincode"):
            if getattr(u, k) is not None: s.draft[k] = getattr(u, k)
        if u.day: s.draft["day"] = u.day.isoformat()
        if u.slot: s.draft["slot"] = u.slot
        return await _address(s, tms)
    if "rto" in i and "reattempt" in i:
        s.stage = "open"
        return say("ask_keep", lang)
    if "reattempt" in i:
        if u.day: s.draft["day"] = u.day.isoformat()
        if u.slot: s.draft["slot"] = u.slot
        return _slot(s, now)
    if "prepaid" in i: return _propose(s, "prepaid")
    if "rto" in i: return _propose(s, "rto")
    if "promise" in i:
        s.stage = "open"
        return say("no_promise", lang)
    if "abuse" in i:
        s.stage, s.outcome, s.needs_ops = "closed", "abuse", True
        return say("close_politely", lang) + _support(s)
    if i & {"want", "yes"}:
        if s.asked == "address": return await _address(s, tms)
        if ndr["reason_code"] == "CUSTOMER_REFUSED" and "want" not in i: return say("ask_keep", lang)
        return _slot(s, now)

    s.confused += 1
    if s.confused >= MAX_CONFUSED: return _handoff(s)
    return say("redirect", lang, brand=ndr["brand"]) + " " + await _next_question(s, ndr, tms, now)


async def _next_question(s: State, ndr: dict, tms: Tms, now: datetime) -> str:
    """Where we were, so an aside does not lose the thread."""
    if s.stage == "confirm": return _readback(s)
    if s.asked in ("address", "line1", "landmark"): return await _address(s, tms)
    if ndr["reason_code"] == "CUSTOMER_REFUSED": return say("ask_keep", s.language)
    return _slot(s, now)


def _asks_status(s: State, u: nlu.Understanding, text: str) -> bool:
    if not nlu.WHEN.search(text): return False
    if u.intents <= {"want", "yes"}: return True
    # "Kal kab aaoge?" after booking tomorrow asks about that slot; it does not change it.
    return (s.stage == "closed" and s.outcome == "reattempt" and u.intents <= {"want", "yes", "reattempt"}
            and (not u.day or u.day.isoformat() == s.draft.get("day")) and (not u.slot or u.slot == s.draft.get("slot")))


def _reaffirms(s: State, u: nlu.Understanding, text: str) -> bool:
    """"Haan bhej do", "yes cancel it", "yes, tomorrow evening": a yes that repeats
    the proposal. Any new detail makes it a change, which is read back again."""
    if not re.match(r"\W*(?:yes|yep|yeah|ok|okay|sure|ha+n?|haanji|ji|sahi|हाँ|हां|जी|ஆம்|ஆமாம்|சரி)(?!\w)", text, re.I): return False
    core = u.intents - {"yes", "want"}
    if core - {s.proposal}: return False
    if u.day and u.day.isoformat() != s.draft.get("day"): return False
    if u.slot and u.slot != s.draft.get("slot"): return False
    return bool(core) or ("want" in u.intents and s.proposal != "rto")


def _use_context(s: State, u: nlu.Understanding, text: str, now: datetime) -> None:
    """Read a bare answer in the light of the question we just asked."""
    clean = text.strip(" .,।")
    if s.asked == "landmark" and not u.line1 and not u.pincode and not u.landmark:
        if "no" in u.intents or re.fullmatch(r"(no|none|nahi|nahin|नहीं|इल्लै|இல்லை)( hai)?", clean, re.I):
            u.landmark = ""
        elif not u.intents and clean: u.landmark = clean
        else: return
        u.intents, u.confident = {"address"}, True
    elif s.asked in ("address", "line1") and not u.intents and len(clean.split()) >= 3 and re.search(r"\d", clean):
        u.line1, u.intents, u.confident = clean, {"address"}, True
    elif s.asked == "slot": _use_slot_context(s, u, clean, now)


def _use_slot_context(s: State, u: nlu.Understanding, clean: str, now: datetime) -> None:
    """"28" and "anytime" only mean something as answers to "when should we come?"."""
    days = valid_days(now)
    number = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?(?: (?:ko|को))?", clean, re.I)
    if number and not u.intents:
        ahead = (now.date() + timedelta(i) for i in range(31))   # too far is refused later, with the days we have
        u.day = next((d for d in ahead if d.day == int(number[1])), None)
        if not u.day: return
    elif nlu.ANY.search(clean) and len(clean.split()) <= 6 and u.intents <= {"want", "reattempt"}:
        day = u.day or (date.fromisoformat(s.draft["day"]) if "day" in s.draft else None)
        slot = u.slot or s.draft.get("slot")
        if not day: day = next(d for d in days if not slot or slot in open_slots(d, now))
        u.day = day
        if not slot: u.slot = next(iter(open_slots(day, now)), None)
    else: return
    u.intents, u.confident = {"reattempt"}, True


async def _address(s: State, tms: Tms) -> str:
    d, lang = s.draft, s.language
    s.stage, s.asked = "open", "address"
    pin = d.get("pincode")
    if pin:
        shaped = re.fullmatch(r"[1-9]\d{5}", pin)
        try: ok = bool(shaped) and await tms.pincode_ok(pin)
        except TmsError: return _handoff(s)
        if not ok:
            del d["pincode"]
            s.bad_pincodes += 1
            if s.bad_pincodes >= MAX_BAD_PINCODES: return _handoff(s)
            return say("unserviceable" if shaped else "bad_pincode", lang, pincode=pin)
    if not d.get("line1"):
        s.asked = "line1"
        return say("ask_line1", lang)
    if not pin: return say("ask_pincode", lang)
    if d.get("landmark") is None:
        s.asked = "landmark"
        return say("ask_landmark", lang)
    return _propose(s, "address_update")


def _slot(s: State, now: datetime) -> str:
    d, days = s.draft, valid_days(now)
    s.stage, s.asked = "open", "slot"
    listed = ", ".join(fmt(x) for x in days)
    if "day" in d:
        day = date.fromisoformat(d["day"])
        late = day == now.date() and d.get("slot") and now.hour >= SLOT_CUTOFF[d["slot"]]
        if day not in days or late:
            del d["day"]
            return say("bad_day", s.language, days=listed)
    if "day" in d and "slot" not in d:          # ask only for what is missing, so they see we heard the rest
        left = open_slots(day, now)
        if len(left) > 1: return say("ask_time", s.language, day=fmt(day), slots=options(left, s.language))
        d["slot"] = left[0]                      # one choice left today: read it back
    if "slot" in d and "day" not in d:
        listed = ", ".join(fmt(x) for x in days if d["slot"] in open_slots(x, now))
        text = say("ask_day", s.language, slot=SLOT[d["slot"]][s.language], days=listed)
        return text[0].upper() + text[1:]
    if "day" not in d: return say("ask_slot", s.language, days=listed)
    return _propose(s, "reattempt")


def _propose(s: State, action: str) -> str:
    if action not in s.allowed: return _handoff(s)
    s.stage, s.proposal, s.asked = "confirm", action, None
    return _readback(s)


def _values(s: State) -> dict:
    d, lang = s.draft, s.language
    if s.proposal == "reattempt":
        return {"day": fmt(date.fromisoformat(d["day"])), "slot": SLOT[d["slot"]][lang]}
    if s.proposal == "address_update":
        return {"address": ", ".join(x for x in (d["line1"], d.get("landmark"), d["pincode"]) if x)}
    return {}


def confirmation(action: str, payload: dict, lang: str) -> str:
    """The "done" message for a change saved outside the chat: by ops, or by a later retry."""
    d, values = payload, {}
    if action == "reattempt": values = {"day": fmt(date.fromisoformat(d["date"])), "slot": SLOT[d["slot"]][lang]}
    if action == "address_update": values = {"address": ", ".join(x for x in (d["line1"], d.get("landmark"), d["pincode"]) if x)}
    return say(f"done_{action}", lang, **values)


def _readback(s: State) -> str:
    return say(f"confirm_{s.proposal}", s.language, **_values(s))


async def _execute(s: State, ndr: dict, tms: Tms, now: datetime) -> str:
    d = s.draft
    payload = {"reattempt": lambda: {"date": d["day"], "slot": d["slot"]},
               "address_update": lambda: {k: d.get(k) for k in ("line1", "landmark", "pincode")}
               }.get(s.proposal, dict)()
    try: await tms.write(s.proposal, ndr, payload)
    except TmsError: return _handoff(s)          # never claim success we do not have
    s.stage, s.outcome = "closed", s.proposal
    s.written.append(s.proposal)
    asked_for_slot = s.proposal == "address_update" and ("day" in d or "slot" in d) and "reattempt" not in s.written
    done = say(f"done_{s.proposal}", s.language, **_values(s))
    if asked_for_slot: return done + " " + _slot(s, now)   # they gave a time along with the address
    return done + (" " + say("warm", s.language) if s.tone == "warm" and s.proposal != "rto" else "")


def _handoff(s: State) -> str:
    s.stage, s.outcome, s.needs_ops = "closed", "handoff", True
    return say("handoff", s.language) + _support(s)


def _support(s: State) -> str:
    return " " + say("support", s.language, contact=s.support) if s.support else ""


def _after_close(s: State, u: nlu.Understanding, now: datetime) -> str:
    """A change after a write is a human's call: couriers are penalised for double bookings."""
    if u.intents & {"address", "reattempt", "prepaid", "rto", "no"}:
        s.needs_ops = True
        return say("handoff", s.language) + _support(s)
    if not u.intents or u.intents & {"status", "want"}:      # a question, or unclear: say where things stand
        d = s.draft
        if s.outcome == "reattempt" and d.get("day") and d.get("slot"):
            return say("status_booked", s.language, day=fmt(date.fromisoformat(d["day"])), slot=SLOT[d["slot"]][s.language])
        if s.outcome == "rto":
            if "want" not in u.intents: return say("status_rto", s.language)
            s.needs_ops = True                               # they changed their mind: a person decides
            return say("handoff", s.language) + _support(s)
        if s.outcome in ("address_update", "prepaid") and "reattempt" not in s.written and "reattempt" in s.allowed:
            return say("not_booked", s.language) + " " + _slot(s, now)
    return say("already_done" if s.outcome in ("reattempt", "address_update", "prepaid", "rto") else "handoff", s.language)
