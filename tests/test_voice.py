"""The voice call: keys act as typed messages, one call per silent customer, and no key can book by accident."""
import asyncio
from datetime import datetime

import pytest

from tests.test_app import A, Rig, ndr          # first: it sets the test environment
from app import agent, config, voice

def tomorrow(): return [d for d in agent.valid_days(datetime.now(agent.IST)) if d > datetime.now(agent.IST).date()][0]

LANGUAGES = ["en", "hinglish", "hi", "ta"]


class Phone:
    """The customer's page: what it shows, and the keys pressed on it."""
    def __init__(self, rig, cid): self.rig, self.url = rig, f"/api/chat/{cid}"
    async def view(self): return (await self.rig.web.get(self.url)).json()["call"]
    async def send(self, **body): r = await self.rig.web.post(self.url + "/call", json=body); assert r.status_code == 200, r.text; return r.json()
    async def answer(self): return await self.send(status="answered")
    async def press(self, key, step=None): return await self.send(key=key, step=(await self.view())["step"] if step is None else step)


async def ringing(lang="en", **kw):
    rig = Rig([ndr(preferred_language=lang, **kw)]); cid = await rig.demo(preferred_language=lang, **kw)
    assert (await rig.web.post(f"/api/ops/conversations/{cid}/call", json={}, auth=A)).status_code == 200
    return rig, cid, Phone(rig, cid)


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("key, wrote", [("1", "reattempt"), ("2", "reattempt"), ("3", "prepaid"), ("4", "rto")])
def test_every_choice_is_read_back_and_saved_once(lang, key, wrote):
    async def go():
        rig, cid, phone = await ringing(lang)
        assert (await phone.view())["status"] == "ringing"
        first = await phone.answer()
        assert first["voice"] == ("hi" if lang == "hinglish" else lang) and set(first["keys"]) == set("123459")
        asked = await phone.press(key)
        assert not rig.tms.applied and set(asked["keys"]) == set("129")          # read back, nothing saved yet
        done = await phone.press("1")
        assert [a[1] for a in rig.tms.applied] == [{"prepaid": "payment-mode"}.get(wrote, wrote)]
        conv = rig.svc.store.get(cid)
        assert conv["outcome"] == wrote and conv["language"] == lang and not conv["needs_ops"]
        assert bool(done["keys"]) == (wrote == "prepaid")                         # a prepaid order still needs a slot
        if wrote == "reattempt": assert conv["state"]["draft"]["slot"] == {"1": "morning", "2": "evening"}[key]
    asyncio.run(go())

@pytest.mark.parametrize("lang", LANGUAGES)
def test_person_stop_and_change(lang):
    async def go():
        rig, cid, phone = await ringing(lang); await phone.answer(); end = await phone.press("5")
        assert rig.svc.store.get(cid)["needs_ops"] and not end["keys"]
        rig, cid, phone = await ringing(lang); await phone.answer(); await phone.press("9")
        assert rig.svc.store.get(cid)["outcome"] == "opt_out" and [a[1] for a in rig.tms.applied] == ["opt-out"]
        assert (await rig.web.post(f"/api/ops/conversations/{cid}/call", json={}, auth=A)).status_code == 409
        rig, cid, phone = await ringing(lang); first = await phone.answer(); await phone.press("1"); again = await phone.press("2")
        assert not rig.tms.applied and set(again["keys"]) == set("123459")          # the rest of that day, then the next one
        assert again["keys"]["2"] == first["keys"]["2"] and first["keys"]["1"] not in again["keys"].values()
        await phone.press("2"); await phone.press("1")
        assert rig.tms.applied[0][2]["slot"] == "evening" and rig.svc.store.get(cid)["state"]["draft"]["day"] == str(tomorrow())
    asyncio.run(go())

def test_a_double_tap_books_nothing():
    async def go():
        rig, cid, phone = await ringing(); step = (await phone.answer())["step"]
        await asyncio.gather(*(phone.press("1", step) for _ in range(4)))
        assert not rig.tms.applied and rig.svc.store.get(cid)["stage"] == "confirm"
        step = (await phone.view())["step"]
        await asyncio.gather(*(phone.press("1", step) for _ in range(4)))
        assert len(rig.tms.applied) == 1
        await phone.press("7", (await phone.view())["step"])                       # a key that does not exist
        assert len(rig.tms.applied) == 1
    asyncio.run(go())

def test_a_lost_tms_reply_still_means_one_booking():
    async def go():
        rig = Rig([ndr()], lose_rate=1); cid = await rig.demo(); phone = Phone(rig, cid)
        await rig.svc.call_now(cid); await phone.answer(); await phone.press("2"); await phone.press("1")
        for _ in range(3): await rig.svc.retry_pending()
        assert len(rig.tms.applied) == 1
    asyncio.run(go())

def silence(monkeypatch, hour=12):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return datetime.now(tz).replace(hour=hour)
    monkeypatch.setattr("app.service.datetime", Clock)
    monkeypatch.setattr(config, "REMINDER_MINUTES", -1); monkeypatch.setattr(voice, "RING_SECONDS", -1)

def kinds(rig, cid): return [e["data"]["status"] if e["kind"] == "call" else e["kind"] for e in rig.svc.store.timeline(cid) if e["kind"] in ("agent", "call", "outcome")]

@pytest.mark.parametrize("channel, hour, want", [
    ("pilot", 12, ["agent", "agent", "ringing", "missed", "outcome"]), ("demo", 23, ["agent", "agent", "ringing", "missed", "outcome"]),
    ("pilot", 23, ["agent", "agent"]), ("eval", 12, ["agent", "agent", "outcome"])])
def test_silence_brings_one_reminder_one_call_then_ops(monkeypatch, channel, hour, want):
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.svc.start(ndr(), "k", channel); silence(monkeypatch, hour)
        for _ in range(6): await rig.svc.remind_due()
        assert kinds(rig, cid) == want
    asyncio.run(go())

def test_who_is_not_called():
    async def go():
        rig = Rig([ndr(i) for i in range(3)])
        call = lambda cid: rig.web.post(f"/api/ops/conversations/{cid}/call", json={}, auth=A)
        cid, _ = await rig.start(); assert (await call(cid)).status_code == 409    # a test-hook chat
        cid = await rig.demo(1); assert (await rig.web.post(f"/api/ops/conversations/{cid}/call", json={})).status_code == 401
        assert (await call(cid)).status_code == 200 and (await call(cid)).status_code == 409     # already ringing
        phone = Phone(rig, cid); await phone.send(status="declined"); assert await phone.view() is None
        assert (await call(cid)).status_code == 200; await rig.svc.takeover(cid, True)
        assert await phone.view() is None; await phone.press("1", 0); assert not rig.tms.applied  # taking over ends the call
        assert (await call(cid)).status_code == 200; await phone.send(status="missed")            # but ops can ring again
        assert (await call(cid)).status_code == 409                                               # three in a row without an answer
        await phone.send(status="dialled"); await phone.send(status="ended"); assert (await call(cid)).status_code == 200
    asyncio.run(go())

@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_customer_can_call_us(lang):
    async def go():
        rig = Rig([ndr(preferred_language=lang)]); cid = await rig.demo(preferred_language=lang); phone = Phone(rig, cid)
        assert (await rig.web.get(phone.url)).json()["can_call"]
        assert (await phone.send(status="dialled"))["status"] == "answered"
        await phone.press("2"); await phone.press("1"); assert len(rig.tms.applied) == 1
        await rig.svc.receive(cid, "STOP")
        assert not (await rig.web.get(phone.url)).json()["can_call"]
        await phone.send(status="ended"); await phone.send(status="dialled"); assert await phone.view() is None
    asyncio.run(go())

@pytest.mark.parametrize("lang", LANGUAGES)
def test_a_second_call_after_a_booking_never_books_again(lang):
    async def go():
        rig, cid, phone = await ringing(lang); await phone.answer(); await phone.press("1"); await phone.press("1"); await phone.send(status="ended")
        await rig.svc.call_now(cid); again = await phone.answer()
        assert set(again["keys"]) == set("459") and str(tomorrow().day) in again["text"]
        asked = await phone.press("4"); assert set(asked["keys"]) == set("129")
        kept = await phone.press("2"); assert not kept["keys"] and str(tomorrow().day) in kept["text"]    # the booking stands
        assert rig.svc.store.get(cid)["stage"] == "closed" and len(rig.tms.applied) == 1
        await phone.send(status="ended"); await phone.send(status="dialled"); assert not (await phone.press("5"))["keys"]
        assert rig.svc.store.get(cid)["needs_ops"]
        await phone.send(status="ended"); await phone.send(status="dialled"); await phone.press("4"); await phone.press("1")
        assert [a[1] for a in rig.tms.applied] == ["reattempt", "rto"] and not rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_a_second_call_after_a_handoff_can_settle_it():
    async def go():
        rig, cid, phone = await ringing(); await phone.answer(); await phone.press("5"); await phone.send(status="ended")
        assert (await rig.web.post(f"/api/ops/conversations/{cid}/messages", json={"text": "We will call you"}, auth=A)).status_code == 200   # no takeover needed
        assert rig.svc.store.get(cid)["mode"] == "human"
        await rig.svc.call_now(cid); await phone.answer()
        assert rig.svc.store.get(cid)["needs_ops"]                                 # hanging up now must not lose it
        await phone.press("1"); await phone.press("1"); conv = rig.svc.store.get(cid)
        assert conv["outcome"] == "reattempt" and not conv["needs_ops"] and len(rig.tms.applied) == 1
    asyncio.run(go())

def test_a_call_after_no_reply_reopens_the_chat(monkeypatch):
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo()
        with monkeypatch.context() as m:
            silence(m)
            for _ in range(5): await rig.svc.remind_due()
        assert rig.svc.store.get(cid)["outcome"] == "no_reply"
        await rig.svc.call_now(cid); phone = Phone(rig, cid); await phone.answer(); await phone.press("1"); await phone.press("1")
        conv = rig.svc.store.get(cid)
        assert conv["outcome"] == "reattempt" and not conv["needs_ops"]
        await phone.send(status="ended"); assert await phone.view() is None
    asyncio.run(go())

@pytest.mark.parametrize("lang", LANGUAGES)
def test_an_address_is_never_spoken_or_guessed(lang):
    async def go():
        rig, cid, phone = await ringing(lang, reason="ADDRESS_ISSUE"); first = await phone.answer()
        assert set(first["keys"]) == set("459")                                    # an address cannot be keyed in
        await rig.svc.receive(cid, "Flat 12, Rose Villa, near City Mall, 411021")
        asked = await phone.view()
        assert "Rose Villa" in asked["text"] and "Rose" not in " ".join(asked["speak"])
        after = await phone.press("1")
        assert len(rig.tms.applied) == 1 and {"1", "2"} <= set(after["keys"])      # now a slot is needed
    asyncio.run(go())

@pytest.mark.parametrize("lang", LANGUAGES)
def test_a_brand_decides_which_keys_exist(lang):
    s, _ = agent.open_conversation(ndr(preferred_language=lang), {"allowed_actions": ["reattempt"]})
    assert set(voice.script(s, ndr(), datetime.now(agent.IST))["keys"]) == set("1259")

def test_dates_are_spoken_in_full():
    assert voice.aloud("deliver on Tue 29 Dec, evening", "en") == "deliver on Tuesday 29 December, evening"
    assert voice.aloud("डिलीवरी Tue 29 Dec", "hi") == "डिलीवरी मंगलवार 29 दिसंबर"

@pytest.mark.parametrize("lang, not_then, any_day", [
    ("en", "I won't be home {day}", "any day is fine, evening"), ("hinglish", "{day} mat aana", "koi bhi din, shaam ko"),
    ("hi", "{day} को मत आना", "किसी भी दिन, शाम को"), ("ta", "{day} வேண்டாம்", "எந்த நாளும் சரி, மாலை")])
def test_a_day_they_ruled_out_is_not_offered_again(lang, not_then, any_day):
    """In the next message, and on a call."""
    async def go():
        first, rig = tomorrow(), Rig([ndr(preferred_language=lang)]); cid = await rig.demo(preferred_language=lang); phone = Phone(rig, cid)
        name = first.strftime("%A").lower() if lang == "en" else f"{first.day} {first.strftime('%B')}"
        shown = agent.fmt(first)
        assert shown not in (await rig.svc.receive(cid, not_then.format(day=name)))[0]
        menu = await phone.send(status="dialled"); assert shown not in " ".join(menu["keys"].values()); await phone.send(status="ended")
        assert shown not in (await rig.svc.receive(cid, any_day))[0]
        back = {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"}[lang]
        assert shown in (await rig.svc.receive(cid, f"{name} {back}"))[0]          # they may change their mind
        assert not rig.tms.applied
    asyncio.run(go())

def test_every_tamil_sentence_of_a_call_is_recorded():
    """A call in Tamil must not depend on a voice the device may not have."""
    from scripts.record_voice import lines
    assert {voice.clip(x) for x in lines()} == {f.name for f in (voice.RECORDED / "ta").glob("*.mp3")}
    async def go():
        for reason in ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE"):
            for keys in (["1", "1"], ["2", "2", "2", "1"], ["3", "1", "1", "1"], ["3", "2", "5"], ["4", "1"], ["4", "2", "9"], ["5"], ["9"]):
                rig, cid, phone = await ringing("ta", reason=reason)
                rig.svc.save_brand("Plum", {"allowed_actions": agent.DEFAULT_BRAND["allowed_actions"], "languages": ["ta"], "tone": "warm", "support": "1800"})
                said = [await phone.answer()]
                if reason == "ADDRESS_ISSUE" and keys[0] in "123":
                    await rig.svc.receive(cid, "Flat 12, Rose Villa, near City Mall, 411021"); said.append(await phone.view()); said.append(await phone.press("1"))
                for key in keys:
                    if key in said[-1]["keys"]: said.append(await phone.press(key))
                await phone.send(status="ended"); await phone.send(status="dialled"); said.append(await phone.view())
                for x in filter(None, said): assert len(x["audio"]) == len(x["speak"]), x["speak"]
    asyncio.run(go())
    s, _ = agent.open_conversation(ndr())
    assert voice.script(s, ndr(), datetime.now(agent.IST))["audio"] == []           # other languages use the device's voice


@pytest.mark.parametrize("lang, welcome", [("en", "Welcome to Dellivery. "), ("hinglish", "Dellivery mein aapka swagat hai. "), ("hi", "Dellivery में आपका स्वागत है। "), ("ta", "Dellivery-க்கு வரவேற்கிறோம். ")])
def test_every_call_opens_with_a_welcome_and_what_it_is_about(lang, welcome):
    s, _ = agent.open_conversation(voice_ndr := {"brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "customer": {"name": "Asha", "preferred_language": lang}, "address": {"city": "Pune"}})
    now = datetime(2026, 12, 28, 9, tzinfo=agent.IST)
    first = voice.script(s, voice_ndr, now)
    assert first["text"].startswith(welcome) and "Plum" in first["text"] and len(first["speak"]) > 3
    s.stage, s.outcome, s.proposal, s.written, s.recall = "closed", "reattempt", "reattempt", ["reattempt"], True
    s.draft = {"day": "2026-12-29", "slot": "evening"}
    again = voice.script(s, voice_ndr, now)
    assert again["text"].startswith(welcome) and "29 Dec" in again["text"] and (lang != "ta" or first["audio"] and again["audio"])
