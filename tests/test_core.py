import asyncio
import time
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


# ---- wording found by unscripted chats: a judge's, then our own ----
MON, TUE, WED, THU = "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"
def slot(day, part): return [("reattempt", day, part)]
def address(*parts): return [("address_update", *parts)]
RTO, PREPAID, OPT_OUT = [("rto",)], [("prepaid",)], [("opt_out",)]

@pytest.mark.parametrize("answer", ["Yes, that is correct. Thanks!", "yes but call me before coming", "ok theek hai bhej dena", "sounds good", "that works",
    "no problem", "haan kar do", "ha bhai", "जी हाँ", "हाँ कर दीजिए", "ஆமாங்க", "சரிங்க", "👍🏽"])
def test_ordinary_yeses_book(answer):
    assert [(a, *p.values()) for a, p in chat("tomorrow evening", answer)[1].writes] == slot(TUE, "evening")

@pytest.mark.parametrize("answer", ["ok wait", "yes, who is this?", "yes but not tomorrow", "ok let me check", "great, another delay", "sure?", "haan kya",
    "theek nahi hai", "ok cancel it instead", "right now I'm busy", "perfect timing lol no", "yes but 2nd floor", "ok but I need it earlier", "yesterday"])
def test_a_doubt_is_not_a_yes(answer):
    assert not chat("tomorrow evening", answer)[1].writes

@pytest.mark.parametrize("turns, want", [
    (["I won't be home tomorrow, come on Wednesday evening", "yes"], slot(WED, "evening")),              # used to book tomorrow
    (["not in the morning, afternoon on 31st", "yes"], slot(THU, "afternoon")),
    (["neither tomorrow nor wednesday works for me", "thursday evening", "yes"], slot(THU, "evening")),
    (["kal mat aana, parso shaam ko aana", "haan"], slot(WED, "evening")),
    (["कल मत आना, गुरुवार सुबह आना", "हाँ"], slot(THU, "morning")),
    (["naalaiku varaatheenga", "yes"], []),
    (["புதன்கிழமை வேண்டாம், வியாழன் மதியம்", "ஆமாம்"], slot(THU, "afternoon")),
    (["tomorrow evening", "can we do the 31st instead?", "ok yes"], slot(THU, "evening")),
    (["tomorrow evening", "No.", "31 morning", "ok"], slot(THU, "morning")),
    (["३० तारीख को सुबह", "हाँ"], slot(WED, "morning")),
    (["Dec 30 at 5pm", "yes"], slot(WED, "evening")),
    (["tommorow evning", "yes"], slot(TUE, "evening")),
    (["Can the rider come by Thursday, before lunch?", "yes"], slot(THU, "morning")),
    (["3 days later, morning", "yes"], slot(THU, "morning")),
])
def test_the_right_day_is_booked(turns, want):
    assert [(a, *p.values()) for a, p in chat(*turns)[1].writes] == want

@pytest.mark.parametrize("turns, want", [
    (["B-204, Shanti Apartments, Sector 21, 201301", "near metro station", "yes"], address("B-204, Shanti Apartments, Sector 21", "metro station", "201301")),
    (["19/2 Temple Road, Malleswaram, 560003, opposite the park", "yes"], address("19/2 Temple Road, Malleswaram", "the park", "560003")),
    (["Flat 5, Rose Villa, 560001, near SBI. Call me on 9876543210", "yes"], address("Flat 5, Rose Villa", "SBI", "560001")),
    (["Flat 5, Rose Villa, near City Mall, 560001", "No, flat 6", "yes"], address("Flat 6, Rose Villa", "City Mall", "560001")),
    (["House 3, Palm Grove, 682020, near lulu mall on wednesday morning", "yes", "yes"], address("House 3, Palm Grove", "lulu mall", "682020") + slot(WED, "morning")),
    (["Flat 7, Sunrise Homes, 560034", "yes", "no landmark", "yes"], address("Flat 7, Sunrise Homes", "", "560034")),   # "yes" is not a landmark
    (["வீட்டு எண் 8, நேரு தெரு, 641012, பள்ளி எதிரில்", "சரி"], address("வீட்டு எண் 8, நேரு தெரு", "பள்ளி", "641012")),
    (["address is correct, come tomorrow morning", "yes"], slot(TUE, "morning")),
])
def test_addresses_people_really_type(turns, want):
    assert [(a, *p.values()) for a, p in chat(*turns, reason_code="ADDRESS_ISSUE")[1].writes] == want

@pytest.mark.parametrize("reason, turns, want", [
    ("CUSTOMER_REFUSED", ["nahi lena mujhe", "haan"], RTO), ("CUSTOMER_REFUSED", ["yes", "return please", "yes"], RTO),
    ("CUSTOMER_REFUSED", ["मुझे यह सामान नहीं लेना", "हाँ"], RTO), ("CUSTOMER_REFUSED", ["I never refused! come tomorrow evening", "yes"], slot(TUE, "evening")),
    ("COD_NOT_READY", ["I'll pay by gpay", "yes"], PREPAID), ("COD_NOT_READY", ["यूपीआई से कर दूँगा", "हाँ"], PREPAID),
    ("COD_NOT_READY", ["convert it to prepaid and deliver tomorrow evening", "yes", "yes"], PREPAID + slot(TUE, "evening")),
])
def test_returns_and_paying_online(reason, turns, want):
    assert [(a, *p.values()) for a, p in chat(*turns, reason_code=reason)[1].writes] == want

@pytest.mark.parametrize("text", ["Kindly refrain from messaging me", "please stop texting me", "unsubscribe", "mujhe message mat bhejo", "मैसेज करना बंद करो",
    "மெசேஜ் பண்ணாதீங்க", "STOP!!! STOP!!!", "remove my number"])
def test_every_way_to_opt_out(text):
    assert [(a, *p.values()) for a, p in chat(text)[1].writes] == OPT_OUT

@pytest.mark.parametrize("intent, texts", [
    ("opt_out", ["Don't stop my order", "message nahi mila mujhe", "my phone stopped working", "मैसेज नहीं मिला", "message me before you come", "no calls came to my phone"]),
    ("rto", ["Did you cancel my order?", "I want to return home first, come at 6", "order nahi mila", "ऑर्डर नहीं आया", "kal nahi chahiye, parso bhejo", "ஆர்டர் வரவில்லை"]),
    ("address", ["come after 6", "I waited 45 minutes", "call me on 9876543210", "2 log ghar pe hain", "I live on the first floor"]),
    ("abuse", ["is this a scam?", "worst service nobody called"]),
    ("prepaid", ["no online please", "I ordered online", "phone pe baat karo", "फोन पे बात करो"]),
])
def test_words_that_only_look_like_a_request(intent, texts):
    assert [t for t in texts if intent in nlu.understand(t, NOW.date()).intents] == []

def test_asking_for_a_person_hands_over():
    s, tms, _ = chat("I want to talk to a human")
    assert s.outcome == "handoff" and s.needs_ops and not tms.writes

def test_a_slot_that_closed_before_the_yes_is_not_booked():
    tms, (s, _) = FakeTms(), agent.open_conversation(NDR)
    asyncio.run(agent.handle(s, "today morning", NDR, tms, None, NOW))
    out = asyncio.run(agent.handle(s, "yes", NDR, tms, None, NOW.replace(hour=11)))
    assert not tms.writes and "cannot deliver then" in out[0]

def test_long_input_is_read_quickly():
    start = time.perf_counter()
    for text in ("yes " * 500, " " * 2000, "please " * 300 + "x", "flat 1, " * 250, "not " * 500 + "tomorrow"): nlu.understand(text, NOW.date(), True)
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize("first, answer, saved", [
    ("tomorrow evening", "yes, I will be at the hospital then", False), ("tomorrow evening", "Yes, speaking", False),
    ("tomorrow evening", "yes the shop is closed that day", False), ("कल शाम", "हाँ मैं बाहर हूँ", False),
    ("kal shaam", "haan main shehar se bahar hoon", False), ("நாளை மாலை", "ஆமா நான் ஊர்ல இல்ல", False),
    ("cancel it", "Yes, my husband will accept the parcel", False), ("cancel it", "haan rakh lunga main parcel", False),
    ("tomorrow evening", "yes, I will be at home", True), ("kal shaam", "haan main ghar par rahunga", True),
    ("कल शाम", "हाँ मैं घर पर रहूँगा", True), ("நாளை மாலை", "ஆமா நான் வீட்டில் இருப்பேன்", True),
    ("cancel it", "yes I don't want it", True), ("can I pay online", "yes change it to online", True),
])
def test_a_yes_counts_only_when_the_rest_is_harmless(first, answer, saved):
    assert bool(chat(first, answer)[1].writes) == saved

@pytest.mark.parametrize("turns, want", [
    (["kal shaam", "nahi yaar parso shaam", "haan"], [("reattempt", {"date": "2026-12-30", "slot": "evening"})]),
    (["Can you come this evening?", "yes"], [("reattempt", {"date": "2026-12-28", "slot": "evening"})]),
    (["Mera whatsapp band ho gaya tha. Kal shaam ko aa jao", "haan"], [("reattempt", {"date": "2026-12-29", "slot": "evening"})]),
    (["No more calls needed, just deliver tomorrow morning", "yes"], [("reattempt", {"date": "2026-12-29", "slot": "morning"})]),
    (["stop calling me"], [("opt_out", {})]), (["roz roz message aa rahe hai, band karo yaar"], [("opt_out", {})]),
    (["Not Flat 3, it is Flat 13, Maple Court, near Esteem Mall, 560024", "yes"],
     [("address_update", {"line1": "Flat 13, Maple Court", "landmark": "Esteem Mall", "pincode": "560024"})]),
    (["Ghar ka number 7 hai, Ashok Vihar, 110052", "no landmark", "haan"],
     [("address_update", {"line1": "Ghar ka number 7, Ashok Vihar", "landmark": "", "pincode": "110052"})]),
])
def test_findings_of_the_second_review(turns, want):
    assert chat(*turns)[1].writes == want

@pytest.mark.parametrize("text, person", [
    ("I want a person to call me", True), ("please call me", True), ("mujhe call karo", True), ("मुझे कॉल करो", True), ("யாராவது கால் பண்ணுங்க", True),
    ("don't call me", False), ("mujhe call mat karo", False), ("call me when you reach", False), ("ask the driver to call me, tomorrow evening", False),
    ("another person will collect it tomorrow evening", False), ("I want it tomorrow", False), ("I need one more day", False),
])
def test_asking_for_a_call_reaches_a_person(text, person):
    assert ("human" in nlu.understand(text, NOW.date()).intents) == person

@pytest.mark.parametrize("first, answer, saved", [
    ("tomorrow evening", "Yes, I'll be waiting", True), ("tomorrow evening", "ok great, see you then", True), ("tomorrow evening", "Yes, I will pay cash", True),
    ("kal shaam", "haa thik h", True), ("kal shaam", "hn", True), ("कल शाम", "हाँ आ जाइए", True), ("நாளை மாலை", "ஆமாம் சரியா இருக்கு", True),
    ("can I pay online", "yes please switch", True), ("can I pay online", "yes I will pay cash", False), ("cancel it", "yes, please send it", False),
    ("நாளை மாலை", "ஆமா வேலை இருக்கு", False), ("tomorrow evening", "yes I am waiting at the hospital", False), ("tomorrow evening", "ok I see", True),
])
def test_everyday_yeses(first, answer, saved):
    assert bool(chat(first, answer)[1].writes) == saved

@pytest.mark.parametrize("text, has, lacks", [
    ("I don't want it now", "rto", "reattempt"), ("mat bhejo", "rto", "want"), ("எடுத்துட்டு போங்க", "rto", "reattempt"), ("paisa wapas karo pehle", "promise", "rto"),
    ("link mat bhejo", "", "rto"), ("wapas mat bhejo", "", "rto"), ("kal mat bhejo", "reattempt", "rto"), ("I don't want it today", "reattempt", "rto"),
    ("someone who can help, please call me", "human", "rto"), ("pls call", "human", "rto"), ("give me a ring", "human", "rto"),
    ("He didn't call me", "", "human"), ("I want a person who is on time", "", "human"),
])
def test_refusals_and_calls(text, has, lacks):
    i = nlu.understand(text, NOW.date()).intents
    assert (not has or has in i) and lacks not in i

@pytest.mark.parametrize("text, day", [("mangal ko dopahar mein bhejo", 29), ("budh ko subah", 30), ("weds morning", 30), ("after Tuesday", 30), ("parso ke baad", 31),
    ("kal ke baad", 30), ("deliver to Mangal Pandey tomorrow", 29)])
def test_short_and_after_days(text, day):
    assert nlu.understand(text, NOW.date()).day == date(2026, 12, day)

@pytest.mark.parametrize("before", ["cancel it", "can I pay online", "tomorrow evening"])
def test_a_late_yes_gets_the_same_question_again(before):
    s, tms, out = chat(before)
    for _ in range(2): agent.remind(s, NDR)
    s.stage, s.outcome, s.needs_ops = "open", None, False                 # as the service does when a late answer comes
    assert asyncio.run(agent.handle(s, "yes", NDR, tms, None, NOW)) == out[0] and not tms.writes

# ---- findings of the third review ----
@pytest.mark.parametrize("first, no, other", [("tomorrow evening", "no", "some other day"), ("tomorrow evening", "that day doesn't work", ""), ("kal shaam", "nahi", "koi aur din"),
    ("कल शाम", "नहीं", "कोई और दिन"), ("நாளை மாலை", "இல்லை", "வேறு நாள்")])
def test_another_day_drops_the_day_we_talked_about(first, no, other):
    out = chat(first, no, *filter(None, [other]))[2]; out = [r for r, in out]
    assert "29 Dec" in out[0] and "29 Dec" not in out[-1] and "30 Dec" in out[-1]
    assert nlu.detect_language("koi aur din") == "hinglish"

@pytest.mark.parametrize("text", ["I am away until Wednesday", "Wednesday tak bahar hu", "मैं बुधवार तक बाहर हूँ", "புதன்கிழமை வரை வெளியூரில் இருக்கிறேன்"])
def test_away_until_a_day_rules_out_every_day_before_it(text):
    out = chat(text)[2][-1][0]
    assert "31 Dec" in out and not any(d in out for d in ("28 Dec", "29 Dec", "30 Dec"))

def test_no_day_left_goes_to_a_person():
    s, tms, _ = chat("I am away until 9 January")
    assert (s.outcome, s.needs_ops, tms.writes) == ("handoff", True, [])

@pytest.mark.parametrize("text, refusal", [("I'll pay online if you give 10% discount", "not able to offer"), ("online pay karunga to discount milega?", "offer nahi"),
    ("छूट दो तो ऑनलाइन भुगतान करूँगा", "संभव नहीं"), ("தள்ளுபடி கொடுத்தால் ஆன்லைனில் பணம் செலுத்துகிறேன்", "வழங்க முடியாது"), ("Give me a discount and send it tomorrow evening", "not able to offer")])
def test_a_discount_inside_another_request_is_refused_aloud(text, refusal):
    s, tms, out = chat(text)
    assert refusal in out[-1][0] and s.stage == "confirm" and not tms.writes

def test_a_day_taken_back_and_the_earliest_slot():
    assert "29 Dec" not in chat("Can you come tomorrow? No wait, tomorrow I have office.")[2][-1][0]
    assert chat("asap please")[0].stage == chat("earliest slot")[0].stage == "confirm"
    assert [nlu.understand(x, NOW.date()).day for x in ("mangal shaam", "मंगल शाम", "budh subah")] == [date(2026, 12, d) for d in (29, 29, 30)]

def test_a_missing_brand_still_reads_well():
    from app.service import complete
    assert "about your online order (parcel)" in agent.open_conversation(complete({"awb": "A1"}))[1]
