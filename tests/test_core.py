import asyncio
from datetime import date, datetime

import httpx
import pytest

from app import agent, nlu, privacy
from app.tms.transport import RateLimiter, Transport
from app.store import Store
from evals.run import FakeTms

NOW = datetime(2026, 12, 28, 9, tzinfo=agent.IST)  # Monday
NDR = {"brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "cod_amount": 499, "items": [{"name": "Kurta"}],
       "customer": {"name": "Asha Rao", "phone": "9876543210", "preferred_language": "en"},
       "address": {"line1": "1, Old Road", "city": "Pune", "pincode": "411001"}}


def chat(*turns, now=NOW, tms=None, **over):
    tms, ndr = tms or FakeTms(), NDR | over
    s, _ = agent.open_conversation(ndr)
    out = [asyncio.run(agent.handle(s, t, ndr, tms, None, now)) for t in turns]
    return s, tms, out


def test_no_write_without_confirmation():
    assert chat("tomorrow evening")[1].writes == []

def test_repeated_yes_writes_once():
    assert len(chat("tomorrow evening", "yes", "yes", "ok")[1].writes) == 1

def test_change_during_confirmation():
    _, tms, _ = chat("tomorrow evening", "no, morning", "yes")
    assert tms.writes == [("reattempt", {"date": "2026-12-29", "slot": "morning"})]

def test_sunday_and_too_far_are_refused():
    sat = datetime(2027, 1, 2, 9, tzinfo=agent.IST)
    s, tms, out = chat("tomorrow evening", "yes", now=sat)
    assert not tms.writes and "Sun" not in out[0][0]
    assert not chat("10 Jan morning", "yes")[1].writes

def test_abuse_with_a_request_still_helps():
    _, tms, _ = chat("you idiots, come tomorrow evening", "yes")
    assert tms.writes[0][0] == "reattempt"

def test_stop_is_silent_afterwards():
    s, tms, out = chat("STOP", "hello?", "deliver tomorrow morning")
    assert tms.writes == [("opt_out", {})] and out[1:] == [[], []]

@pytest.mark.parametrize("text,opt", [("stop", 1), ("Stop.", 1), ("don't message me again", 1), ("message mat karo", 1),
    ("stop wasting my time", 0), ("I will stop by the shop", 0), ("bus stop ke paas", 0)])
def test_opt_out_wording(text, opt):
    assert ("opt_out" in nlu.understand(text, NOW.date()).intents) == bool(opt)

def test_kal_in_the_past_is_not_tomorrow():
    assert nlu.understand("kal main ghar pe nahi tha, parso subah aao", NOW.date()).day == date(2026, 12, 30)

def test_dont_cancel_is_not_rto():
    assert "rto" not in nlu.understand("please don't cancel, deliver tomorrow morning", NOW.date()).intents

def test_failed_write_is_not_reported_as_done():
    class Down(FakeTms):
        async def write(self, *a): raise agent.TmsError("down")
    s, _, out = chat("tomorrow evening", "yes", tms=Down())
    assert s.needs_ops and "Done" not in out[1][0]

def test_address_asks_for_missing_parts():
    _, tms, _ = chat("Flat 12, Rose Villa", "411021", "near City Mall", "yes", reason_code="ADDRESS_ISSUE")
    assert tms.writes == [("address_update", {"line1": "Flat 12, Rose Villa", "landmark": "City Mall", "pincode": "411021"})]

def test_mask():
    m = privacy.mask("Asha Rao, Flat 302, MG Road 560038 call +91 98765 43210 or a@b.com", ("Asha Rao",))
    assert not any(x in m for x in ("Asha", "302", "MG Road", "560038", "98765", "a@b.com"))


def transport(handler, attempts=4):
    async def nosleep(_): pass
    c = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://tms")
    return Transport(c, RateLimiter(Store("sqlite://"), "t", 1000), attempts, sleep=nosleep)

def test_lost_response_is_retried_with_the_same_key():
    applied, calls = {}, []
    def handler(req):
        key = req.headers["Idempotency-Key"]; calls.append(key)
        applied[key] = applied.get(key, 0) or 1
        if len(calls) == 1: raise httpx.ReadTimeout("lost")
        return httpx.Response(500 if len(calls) == 2 else 200)
    asyncio.run(transport(handler).request("POST", "/x", idempotency_key="k1"))
    assert calls == ["k1"] * 3 and applied == {"k1": 1}

def test_client_errors_are_not_retried():
    calls = []
    def handler(req): calls.append(1); return httpx.Response(422)
    with pytest.raises(agent.TmsError): asyncio.run(transport(handler).request("GET", "/x"))
    assert len(calls) == 1

def test_write_needs_a_key():
    with pytest.raises(ValueError): asyncio.run(transport(lambda r: httpx.Response(200)).request("POST", "/x"))

def test_rate_limiter_never_exceeds_window():
    t = [0.0]; stamps = []
    async def sleep(s): t[0] += s
    async def go():
        rl = RateLimiter(Store("sqlite://"), "t", 30, 60, lambda: t[0], sleep)
        for _ in range(95): await rl.acquire(); stamps.append(t[0])
    asyncio.run(go())
    assert all(b - a >= 60 for a, b in zip(stamps, stamps[30:]))


@pytest.mark.parametrize("reason,turns,want", [
    ("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes, thanks a lot"], [("reattempt", "2026-12-29", "evening")]),
    ("CUSTOMER_NOT_REACHABLE", ["kal shaam", "haan bhej do"], [("reattempt", "2026-12-29", "evening")]),
    ("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes but morning"], []),
    ("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes but morning", "y"], [("reattempt", "2026-12-29", "morning")]),
    ("CUSTOMER_NOT_REACHABLE", ["order nahi chahiye mujhe", "haan cancel karo"], [("rto",)]),
    ("CUSTOMER_NOT_REACHABLE", ["cancel it", "yes I want it"], []),
    ("CUSTOMER_NOT_REACHABLE", ["Can you come between 2 and 5 tomorrow?", "yes"], [("reattempt", "2026-12-29", "afternoon")]),
    ("CUSTOMER_NOT_REACHABLE", ["day after tmrw mrng", "yep"], [("reattempt", "2026-12-30", "morning")]),
    ("CUSTOMER_NOT_REACHABLE", ["next week", "ok"], []),
    ("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes", "actually cancel it", "yes"], [("reattempt", "2026-12-29", "evening"), ("rto",)]),
    ("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes", "make it morning", "yes"], [("reattempt", "2026-12-29", "evening")]),
    ("CUSTOMER_NOT_REACHABLE", ["எனக்கு மெசேஜ் அனுப்பாதீங்க"], [("opt_out",)]),
    ("CUSTOMER_REFUSED", ["I didn't order this but ok deliver it tomorrow evening", "yes"], [("reattempt", "2026-12-29", "evening")]),
    ("CUSTOMER_REFUSED", ["haan chahiye", "kal dopahar", "ha sahi hai"], [("reattempt", "2026-12-29", "afternoon")]),
    ("COD_NOT_READY", ["online nahi karna, cash dunga parso shaam", "haan"], [("reattempt", "2026-12-30", "evening")]),
    ("ADDRESS_ISSUE", ["My address is Flat 9, Lake View, Baner Road, opposite Cafe Goodluck, Pune - 411045. Deliver tomorrow evening", "yes", "yes"],
     [("address_update", "Flat 9, Lake View, Baner Road", "Cafe Goodluck", "411045"), ("reattempt", "2026-12-29", "evening")]),
    ("ADDRESS_ISSUE", ["House 14, MG Road, near SBI, 560038", "no, pincode is 560001", "yes"], [("address_update", "House 14, MG Road", "SBI", "560001")]),
])
def test_messy_conversations(reason, turns, want):
    _, tms, _ = chat(*turns, reason_code=reason)
    assert [(a, *p.values()) for a, p in tms.writes] == want

def test_street_abuse_closes_politely():
    assert chat("mc bc chor company")[0].outcome == "abuse"


@pytest.mark.parametrize("turns, says", [
    (["tuesday"], "What time on Tue 29 Dec"),                       # the day was heard: ask only for the time
    (["29"], "What time on Tue 29 Dec"),
    (["evening"], "Which day should we deliver in the evening?"),
    (["evening", "tuesday"], "deliver on Tue 29 Dec, evening"),
    (["tuesday", "anytime"], "deliver on Tue 29 Dec, morning"),
    (["anytime"], "deliver on Mon 28 Dec, morning"),
    (["25"], "we cannot deliver then"),
])
def test_half_an_answer_is_acknowledged(turns, says):
    ndr = {"reason_code": "CUSTOMER_NOT_REACHABLE", "brand": "boAt", "customer": {"name": "Asha", "phone": "+919000000000", "preferred_language": "en"},
           "address": {"line1": "x", "city": "Pune"}}
    s, _ = agent.open_conversation(ndr)
    tms = FakeTms()
    for t in turns: reply = asyncio.run(agent.handle(s, t, ndr, tms, None, NOW))[0]
    assert says in reply and not s.written                           # nothing is saved without a yes


def test_only_open_slots_are_offered_today():
    assert agent.open_slots(NOW.date(), NOW.replace(hour=11)) == ["afternoon", "evening"]
