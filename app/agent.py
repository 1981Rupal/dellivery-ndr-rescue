"""Conversation policy: a small state machine. Code decides, not the model.

Every TMS write needs an explicit customer "yes" to a read-back first, and the
customer is told "done" only after the TMS has accepted the write.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from . import nlu, privacy, when
from .replies import SLOT, T, fmt, options, say

IST = ZoneInfo("Asia/Kolkata")
SLOT_CUTOFF = {"morning": 10, "afternoon": 14, "evening": 18}  # latest hour to book the slot today
MAX_CONFUSED, MAX_BAD_PINCODES = 3, 3
ADDRESS_STEPS = ("address", "line1", "landmark")   # State.asked while an address is being collected
INTENT = {"address_update": "address"}             # a proposal's name in nlu, where it differs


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
    ruled_out: list[str] = field(default_factory=list)  # days (iso) they said they cannot do
    proposal: str | None = None
    asked: str | None = None
    confused: int = 0
    bad_pincodes: int = 0
    reminded: bool = False
    call: str | None = None          # ringing | answered | missed | declined | ended (see voice.py)
    called_at: float = 0
    calls: int = 0
    unanswered: int = 0              # calls in a row that nobody answered
    recall: bool = False             # this call reached a delivery that is already settled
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


def free_days(s: State, now: datetime) -> list[date]:
    """The days to offer: not one they already ruled out."""
    return [d for d in valid_days(now) if d.isoformat() not in s.ruled_out]


def bookable(d: dict, now: datetime) -> bool:
    """Can this day and slot still be booked? Asked again just before every write."""
    day = date.fromisoformat(d["day"])
    return day in valid_days(now) and d["slot"] in open_slots(day, now)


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
        if s.stage == "confirm": s.asked = "again"      # a late "yes" gets this question again
        s.stage, s.outcome, s.needs_ops = "closed", "no_reply", True
        return None
    s.reminded = True
    return say("reminder", s.language, brand=ndr["brand"])


async def handle(s: State, text: str, ndr: dict, tms: Tms, llm, now: datetime) -> list[str]:
    if s.outcome == "opt_out": return []
    reply = await _handle(s, text, ndr, tms, llm, now.astimezone(IST))
    # "I'll pay online if you give 10% off": say no before going on, or a later yes looks like a deal.
    if s.stage != "closed" and nlu.PROMISE.search(nlu.normalise(text)) and reply != say("no_promise", s.language): reply = say("no_offer", s.language) + " " + reply
    s.last_agent = reply
    return [reply]


async def _handle(s: State, text: str, ndr: dict, tms: Tms, llm, now: datetime) -> str:
    today, text = now.date(), nlu.normalise(text)
    u = nlu.understand(text, today, s.asked in ADDRESS_STEPS or (s.stage == "confirm" and s.proposal == "address_update"))
    if u.language in s.languages: s.language = u.language
    lang = s.language

    if nlu.OTHER_DAY.search(text) and not u.day and u.intents <= {"yes", "no", "want", "reattempt"} and s.asked not in ADDRESS_STEPS \
            and (s.stage != "confirm" or s.proposal == "reattempt"):
        if s.stage != "closed" and "day" in s.draft and not u.ruled_out: u.ruled_out = [(date.fromisoformat(s.draft["day"]), None)]
        u.intents, u.confident = {"reattempt"}, True
    # "Not tomorrow" holds for the whole chat, until they name that day themselves.
    said = s.ruled_out + [d.isoformat() for d, slot in u.ruled_out if d and not slot]
    s.ruled_out = sorted({*said} - {u.day.isoformat() if u.day else ""})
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
        s.stage, s.outcome, s.needs_ops = "closed", "opt_out", False   # nobody may write now. Stop messaging even if the TMS call fails
        try: await tms.write("opt_out", ndr, {})
        except TmsError: s.needs_ops = True
        return say("opted_out", lang)
    if s.stage == "closed":
        # An address fix or prepaid switch books no slot, so a first slot may still follow.
        first_slot = "reattempt" in i and s.outcome in ("address_update", "prepaid") and "reattempt" not in s.written
        # Cancelling a booked slot cannot double-book anyone, so it needs no person.
        cancel = i & {"rto", "reattempt", "address"} == {"rto"} and s.outcome in ("reattempt", "address_update")
        if not first_slot and not cancel: return _after_close(s, u, now)

    if s.stage == "confirm" and _agrees(s, u, text, now): return await _execute(s, ndr, tms, now)
    if s.stage == "confirm" and i == {"no"}:
        if s.proposal == "rto" and "reattempt" in s.written:         # the booking they thought of cancelling stands
            s.stage = "closed"
            return say("status_booked", lang, day=fmt(date.fromisoformat(s.draft["day"])), slot=SLOT[s.draft["slot"]][lang])
        s.stage, s.asked = "open", "address" if s.proposal == "address_update" else None
        return say("ask_change", lang)

    if "human" in i: return _handoff(s)
    if s.asked == "again" and i == {"yes"}: return _slot(s, now) if s.proposal == "reattempt" else _propose(s, s.proposal)
    if s.asked in ADDRESS_STEPS and not _address_parts(s) and nlu.SAME_ADDRESS.search(text) and not nlu.doubts(text) and "address" not in i:
        if u.day: s.draft["day"] = u.day.isoformat()
        if u.slot: s.draft["slot"] = u.slot
        return _slot(s, now)
    if "status" in i:
        question = await _next_question(s, ndr, tms, now)
        return question if s.stage == "confirm" else say("not_booked", lang) + " " + question
    if i & {"address", "reattempt", "prepaid", "rto"}: s.confused = 0
    if "address" in i or "reattempt" in i: _note_time(s, u)
    if "address" in i:
        if u.line1: s.draft["line1"] = nlu.merge_line1(s.draft.get("line1"), u.line1)
        for k in ("landmark", "pincode"):
            if getattr(u, k) is not None: s.draft[k] = getattr(u, k)
        return await _address(s, tms)
    if s.stage == "confirm" and s.proposal == "reattempt" and "reattempt" in i: i.discard("rto")    # "vendaam, kaalai": not then, but still deliver
    if "rto" in i and "reattempt" in i:
        s.stage, s.asked = "open", "keep"
        return say("ask_keep", lang)
    if "reattempt" in i and "prepaid" in i and "prepaid" in s.allowed: return _propose(s, "prepaid")   # the slot is asked after it
    if "reattempt" in i:
        # A time given halfway through an address waits until the address is done.
        if s.asked in ADDRESS_STEPS and _address_parts(s): return await _address(s, tms)
        return _slot(s, now)
    if "prepaid" in i: return _propose(s, "prepaid")
    if "rto" in i: return _propose(s, "rto")
    if "promise" in i:
        s.stage, s.asked = "open", "keep"
        return say("no_promise", lang)
    if "abuse" in i:
        s.stage, s.outcome, s.needs_ops = "closed", "abuse", True
        return say("close_politely", lang) + _support(s)
    if s.stage == "confirm" and "yes" in i and not "want" in i:      # a yes with something else in it: read it back again
        s.confused += 1
        return _handoff(s) if s.confused >= MAX_CONFUSED else readback(s)
    if i & {"want", "yes"} and s.asked in ADDRESS_STEPS and s.confused < MAX_CONFUSED - 1:      # "yes" is not an address
        s.confused += 1
        return await _address(s, tms)
    either_or = s.asked == "keep" or (ndr["reason_code"] == "CUSTOMER_REFUSED" and not s.asked)
    if "want" in i or ("yes" in i and not either_or): return _slot(s, now)

    s.confused += 1
    if s.confused >= MAX_CONFUSED: return _handoff(s)
    if either_or and i & {"yes", "no"}:              # "yes" does not answer "delivered, or returned?"
        s.asked = "keep"
        return say("ask_keep_again", lang)
    return say("redirect", lang, brand=ndr["brand"]) + " " + await _next_question(s, ndr, tms, now)


async def _next_question(s: State, ndr: dict, tms: Tms, now: datetime) -> str:
    """Where we were, so an aside does not lose the thread."""
    if s.stage == "confirm": return readback(s)
    if s.asked in ("address", "line1", "landmark"): return await _address(s, tms)
    if ndr["reason_code"] == "CUSTOMER_REFUSED": return say("ask_keep", s.language)
    return _slot(s, now)


def _asks_status(s: State, u: nlu.Understanding, text: str) -> bool:
    if not nlu.WHEN.search(text): return False
    if u.intents <= {"want", "yes"}: return True
    # "Kal kab aaoge?" after booking tomorrow asks about that slot; it does not change it.
    return (s.stage == "closed" and s.outcome == "reattempt" and u.intents <= {"want", "yes", "reattempt"}
            and (not u.day or u.day.isoformat() == s.draft.get("day")) and (not u.slot or u.slot == s.draft.get("slot")))


def _agrees(s: State, u: nlu.Understanding, text: str, now: datetime) -> bool:
    """A yes to what we just read back: "yes", "haan bhej do", "yes, tomorrow evening".
    Any new detail, question or doubt is not a yes: it is read back again."""
    if "?" in text or nlu.KEEP.search(text): return False
    bare = privacy.PHONE.sub(" ", when.read(text, now.date()).rest)    # without the day and slot, checked below
    if s.proposal == "address_update":
        if u.line1 and u.line1.lower() in s.draft["line1"].lower(): u.line1 = s.draft["line1"]      # "yes, flat 9 is correct"
        for part in (s.draft["line1"], s.draft["line1"].split(",")[0], s.draft.get("landmark"), s.draft["pincode"]): bare = re.sub(re.escape(part or " "), " ", bare, flags=re.I)
    if not nlu.plain_yes(bare, s.proposal): return False
    if u.intents - {"yes", "want", "abuse", INTENT.get(s.proposal, s.proposal)}: return False
    if s.proposal == "rto" and "want" in u.intents: return False       # "yes, I want it"
    new = {"day": u.day and u.day.isoformat(), "slot": u.slot, "line1": u.line1, "landmark": u.landmark, "pincode": u.pincode}
    return not u.ruled_out and all(v is None or v == s.draft.get(k) for k, v in new.items())


def _address_parts(s: State) -> bool: return any(k in s.draft for k in ("line1", "landmark", "pincode"))


def _note_time(s: State, u: nlu.Understanding) -> None:
    """Keep the day and slot they gave, and forget one they have just ruled out."""
    for day, slot in u.ruled_out:
        if day and s.draft.get("day") == day.isoformat() and slot in (None, s.draft.get("slot")): del s.draft["day"]
        elif not day and slot and s.draft.get("slot") == slot: del s.draft["slot"]
    if u.day: s.draft["day"] = u.day.isoformat()
    if u.slot: s.draft["slot"] = u.slot


def _use_context(s: State, u: nlu.Understanding, text: str, now: datetime) -> None:
    """Read a bare answer in the light of the question we just asked."""
    clean = text.strip(" .,।!")
    if s.asked == "slot": return _use_slot_context(s, u, clean, now)
    if s.asked not in ADDRESS_STEPS or u.intents - {"no", "yes"}: return
    if s.asked == "landmark" and nlu.DONT_KNOW.search(clean): u.landmark = ""
    elif s.asked == "landmark" and re.fullmatch(r"(no|none|(?:koi )?nahin?|nahi|illa+|nothing|na|नहीं|कोई नहीं|இல்லை)( hai| है)?", clean, re.I): u.landmark = ""
    else:
        answer = re.sub(r"^\W*(?:yes|no|haan?|nahi|ok|हाँ|ஆம்)[\s,.]+", "", clean, flags=re.I)      # "yes, SBI bank"
        if nlu.agrees(answer) or nlu.doubts(answer) or privacy.PHONE.search(answer) or not re.search(r"[^\W\d_]{2}", answer): return   # not an answer: ask again
        if re.search(r"\d", answer) and "line1" not in s.draft: u.line1 = answer
        elif s.asked == "landmark" or ("line1" in s.draft and "landmark" not in s.draft and nlu.PLACE.search(answer)): u.landmark = answer
        else: return
    u.intents, u.confident = {"address"}, True


def _use_slot_context(s: State, u: nlu.Understanding, clean: str, now: datetime) -> None:
    """"28" and "anytime" only mean something as answers to "when should we come?"."""
    days = free_days(s, now) or valid_days(now)
    if not u.intents and re.fullmatch(r"\d{1,2}", clean):
        u.day = when.on(now.date(), int(clean))      # too far is refused later, with the days we have
        if not u.day: return
    elif nlu.ANY.search(clean) and (u.day or len(clean.split()) <= 6) and u.intents <= {"want", "reattempt"} and not u.ruled_out:
        day = u.day or (date.fromisoformat(s.draft["day"]) if "day" in s.draft else None)
        slot = u.slot or s.draft.get("slot")
        if not day: day = next((d for d in days if not slot or slot in open_slots(d, now)), None)
        if not day: return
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
    offer = free_days(s, now)
    if not offer and "day" not in d: return _handoff(s)      # no day we have suits them: a person arranges it
    listed = ", ".join(fmt(x) for x in offer)
    if "day" in d:
        day = date.fromisoformat(d["day"])
        if day not in days or ("slot" in d and not bookable(d, now)):
            del d["day"]
            if not offer: return _handoff(s)
            return say("bad_day", s.language, days=listed)
    if "day" in d and "slot" not in d:          # ask only for what is missing, so they see we heard the rest
        left = open_slots(day, now)
        if len(left) > 1: return say("ask_time", s.language, day=fmt(day), slots=options(left, s.language))
        d["slot"] = left[0]                      # one choice left today: read it back
    if "slot" in d and "day" not in d:
        fits = [x for x in offer if d["slot"] in open_slots(x, now)]
        if not fits:                             # only today is left, and that slot is over
            del d["slot"]
            return say("bad_day", s.language, days=listed)
        listed = ", ".join(map(fmt, fits))
        text = say("ask_day", s.language, slot=SLOT[d["slot"]][s.language], days=listed)
        return text[0].upper() + text[1:]
    if "day" not in d: return say("ask_slot", s.language, days=listed)
    return _propose(s, "reattempt")


def _propose(s: State, action: str) -> str:
    if action not in s.allowed: return _handoff(s)
    s.stage, s.proposal, s.asked = "confirm", action, None
    return readback(s)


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


def readback(s: State) -> str:
    return say(f"confirm_{s.proposal}", s.language, **_values(s))


async def _execute(s: State, ndr: dict, tms: Tms, now: datetime) -> str:
    d = s.draft
    if s.proposal not in s.allowed: return _handoff(s)                               # ops changed the brand's rules meanwhile
    if s.proposal == "reattempt" and not bookable(d, now): return _slot(s, now)      # the "yes" came after the cut-off
    payload = {"reattempt": lambda: {"date": d["day"], "slot": d["slot"]},
               "address_update": lambda: {k: d.get(k) for k in ("line1", "landmark", "pincode")}
               }.get(s.proposal, dict)()
    try: await tms.write(s.proposal, ndr, payload)
    except TmsError: return _handoff(s)          # never claim success we do not have
    s.stage, s.outcome = "closed", s.proposal
    s.written.append(s.proposal)
    asked_for_slot = s.proposal in ("address_update", "prepaid") and ("day" in d or "slot" in d) and "reattempt" not in s.written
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
    if u.intents & {"address", "reattempt", "prepaid", "rto", "no", "human"}:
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
