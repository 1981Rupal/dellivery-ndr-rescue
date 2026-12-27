"""End to end through HTTP, against a TMS that fails and loses responses."""
import os
os.environ.update(DATABASE_URL="sqlite://", EVAL_HOOKS="1", OPS_PASSWORD="pw", TMS_BACKOFF="0", TMS_API_KEY="", ANTHROPIC_API_KEY="")
import asyncio
import json
import pathlib
from collections import Counter
from datetime import datetime, timedelta

import httpx
import pytest

from app import agent, config, main, service
from app.service import Service
from app.store import Store
from app.tms.client import TmsClient
from tests.fake_tms import make

A = ("ops", "pw")


def ndr(i=0, reason="CUSTOMER_NOT_REACHABLE", brand="Plum", **c):
    return {"ndr_id": f"N{i}", "awb": f"A{i}", "brand": brand, "reason_code": reason, "courier_remark": "x", "attempt_no": 1,
            "payment_mode": "COD", "cod_amount": 499, "items": [{"name": "Kurta", "qty": 1}],
            "customer": {"name": "Asha Rao", "phone": f"98765{i:05}", "preferred_language": "en"} | c,
            "address": {"line1": "1, Old Road", "city": "Pune", "pincode": "411001"}}


class Rig:
    def __init__(self, ndrs, **chaos):
        self.tms = make(ndrs, **chaos)
        self.svc = main.app.state.svc = Service(Store("sqlite://"), httpx.AsyncClient(transport=httpx.ASGITransport(self.tms), base_url="http://tms"))
        self.web = httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url="http://app")
    async def start(self, awb="A0", key="k"):
        r = await self.web.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key}); assert r.status_code == 200, r.text
        return r.json()["conversation_id"], r.json()["messages"]
    async def demo(self, i=0, **kw):                      # as "New test shipment" in the console does
        return (await self.svc.start(ndr(i, **kw), "k", "demo"))[0]
    async def say(self, cid, text):
        r = await self.web.post(f"/api/eval/conversations/{cid}/messages", json={"text": text}); assert r.status_code == 200, r.text
        return [m["text"] for m in r.json()["messages"]]


def bookable():  # a relative day that is valid whatever today is
    now = datetime.now(agent.IST)
    return "tomorrow" if (now + timedelta(1)).weekday() != 6 else "day after tomorrow"


def test_no_double_reschedule_when_tms_fails_and_loses_responses():
    async def go():
        n = 25
        for seed in range(4):
            rig = Rig([ndr(i) for i in range(n)], error_rate=.2, lose_rate=.4, seed=seed)
            for i in range(n):
                cid, _ = await rig.start(f"A{i}", key=f"k{i}")   # own key each: the rate limit is per key
                await rig.say(cid, f"{bookable()} evening")
                await rig.say(cid, "yes"); await rig.say(cid, "yes")
            for _ in range(5): await rig.svc.retry_pending()
            assert rig.tms.chaos["lost"] and rig.tms.chaos["500"]
            assert Counter(a[0] for a in rig.tms.applied) == {f"A{i}": 1 for i in range(n)}
    asyncio.run(go())

def test_second_conversation_cannot_book_a_second_slot():
    async def go():
        rig = Rig([ndr()])
        for slot in ("evening", "morning"):
            cid, _ = await rig.start(); await rig.say(cid, f"{bookable()} {slot}"); await rig.say(cid, "yes")
        assert len(rig.tms.applied) == 1
        assert rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_stop_blocks_every_later_message():
    async def go():
        rig = Rig([ndr()])
        cid, _ = await rig.start()
        assert len(await rig.say(cid, "STOP")) == 1
        assert await rig.say(cid, "hello") == []
        assert (await rig.start())[1] == []
        await rig.svc.takeover(cid, True)
        assert (await rig.web.post(f"/api/ops/conversations/{cid}/messages", json={"text": "hi"}, auth=A)).status_code == 409
        assert [a[1] for a in rig.tms.applied] == ["opt-out"]
    asyncio.run(go())

def test_human_takeover_silences_the_bot():
    async def go():
        rig = Rig([ndr()])
        cid = await rig.demo()
        p = f"/api/ops/conversations/{cid}"
        assert (await rig.web.post(p + "/messages", json={"text": "hi"}, auth=A)).status_code == 409
        await rig.web.post(p + "/takeover", json={"human": True}, auth=A)
        assert await rig.say(cid, "tomorrow evening") == []
        assert (await rig.web.post(p + "/messages", json={"text": "This is Fatima"}, auth=A)).status_code == 200
        assert (await rig.web.get(f"/api/chat/{cid}")).json()["messages"][-1]["text"] == "This is Fatima"
        assert (await rig.web.post(p + "/action", json={"action": "rto"}, auth=A)).status_code == 200
        assert [a[1] for a in rig.tms.applied] == ["rto"]
    asyncio.run(go())

def test_unserviceable_pincode_then_address_then_slot():
    async def go():
        rig = Rig([ndr(reason="ADDRESS_ISSUE")])
        cid, _ = await rig.start()
        assert "560999" in (await rig.say(cid, "Flat 12, Rose Villa, near City Mall, 560999"))[0] and not rig.tms.applied
        await rig.say(cid, "411021"); await rig.say(cid, "yes")
        await rig.say(cid, f"{bookable()} evening"); await rig.say(cid, "yes")
        assert [a[1] for a in rig.tms.applied] == ["address", "reattempt"]
        assert rig.tms.applied[0][2] == {"line1": "Flat 12, Rose Villa", "landmark": "City Mall", "city": "Pune", "pincode": "411021"}
    asyncio.run(go())

def test_one_reminder_then_ops(monkeypatch):
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start()
        monkeypatch.setattr(config, "REMINDER_MINUTES", -1)
        for _ in range(4): await rig.svc.remind_due()
        kinds = [e["kind"] for e in rig.svc.store.timeline(cid)]
        assert kinds.count("agent") == 2 and rig.svc.store.get(cid)["outcome"] == "no_reply" and rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_polling_reads_all_pages_once_and_metrics(monkeypatch):
    async def nosleep(_): pass
    async def go():
        monkeypatch.setattr(config, "TMS_API_KEY", "pilot")
        rig = Rig([ndr(i) for i in range(120)])
        monkeypatch.setattr("app.tms.client.asyncio.sleep", nosleep)
        await rig.svc.poll(); await rig.svc.poll()
        r = await rig.web.get("/api/ops/conversations", auth=A)
        assert r.json()["total"] == 120 and "tms_api_key" not in r.text
        cid = r.json()["items"][0]["id"]
        await rig.svc.receive(cid, f"{bookable()} evening"); await rig.svc.receive(cid, "yes")
        m = (await rig.web.get("/api/ops/metrics", auth=A)).json()
        assert (m["contacted"], m["resolved"], m["rescued"]) == (120, 1, 1)
    asyncio.run(go())

def test_console_needs_password_and_hooks_need_flag(monkeypatch):
    async def go():
        rig = Rig([ndr()])
        assert (await rig.web.get("/api/ops/metrics")).status_code == 401
        assert (await rig.web.get("/api/ops/metrics", auth=("ops", "no"))).status_code == 401
        monkeypatch.setattr(config, "EVAL_HOOKS", False)
        assert (await rig.web.post("/api/eval/conversations", json={"awb": "A0", "tms_api_key": "k"})).status_code == 404
    asyncio.run(go())

def test_brand_rules():
    async def go():
        rig = Rig([ndr(brand="Acme Demo", reason="COD_NOT_READY")]); cid, _ = await rig.start()
        await rig.say(cid, "can I pay online?"); await rig.say(cid, "yes")
        assert not rig.tms.applied and rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_llm_sees_no_pii():
    seen = []
    class Spy:
        async def read(self, masked, last, today): seen.append(masked + last); return None, {"input_tokens": 1, "output_tokens": 1}
    async def go():
        rig = Rig([ndr()]); rig.svc.llm = Spy(); cid, _ = await rig.start()
        await rig.say(cid, "asha here 9876500000 hmm who gave you this")
    asyncio.run(go())
    assert seen and not any(x in seen[0] for x in ("Asha", "asha", "98765", "Old Road"))


def test_lost_database_cannot_double_book():
    """Our records are wiped (a redeploy on free hosting); the TMS still decides."""
    async def go():
        rig = Rig([ndr()])
        cid, _ = await rig.start(); await rig.say(cid, f"{bookable()} evening"); await rig.say(cid, "yes")
        for slot, applied in (("morning", 1), ("evening", 1)):
            rig.svc = main.app.state.svc = Service(Store("sqlite://"), rig.svc.http)    # empty database
            cid, _ = await rig.start(); await rig.say(cid, f"{bookable()} {slot}"); out = await rig.say(cid, "yes")
            assert len(rig.tms.applied) == applied
        assert rig.svc.store.get(cid)["outcome"] == "reattempt" and "Done" in out[0]
        kinds = [e["data"].get("by") for e in rig.svc.store.timeline(cid) if e["kind"] == "tms_ok"]
        assert kinds == ["already in TMS"]
    asyncio.run(go())

def test_no_reattempt_after_return_was_confirmed():
    async def go():
        rig = Rig([ndr(reason="CUSTOMER_REFUSED")])
        cid, _ = await rig.start(); await rig.say(cid, "I never ordered this"); await rig.say(cid, "yes")
        rig.svc = main.app.state.svc = Service(Store("sqlite://"), rig.svc.http)
        cid, _ = await rig.start(); await rig.say(cid, f"actually I want it, {bookable()} evening"); await rig.say(cid, "yes")
        assert [a[1] for a in rig.tms.applied] == ["rto"] and rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_stop_in_one_test_does_not_silence_the_next():
    """The sandbox gives every generated NDR the same phone: test opt-outs are per shipment."""
    async def go():
        rig = Rig([ndr(0, phone="9167021521"), ndr(1, phone="9167021521")])
        cid, _ = await rig.start("A0"); await rig.say(cid, "STOP")
        assert (await rig.start("A0"))[1] == []
        assert len((await rig.start("A1"))[1]) == 1
    asyncio.run(go())

def test_pilot_stop_covers_the_customers_other_shipments(monkeypatch):
    async def go():
        monkeypatch.setattr(config, "TMS_API_KEY", "pilot")
        rig = Rig([ndr(0, phone="9000000001"), ndr(1, phone="9000000001"), ndr(2, phone="9000000002")])
        cid, texts = await rig.svc.start(ndr(0, phone="9000000001"), "pilot", "pilot")
        await rig.svc.receive(cid, "STOP")
        assert (await rig.svc.start(ndr(1, phone="9000000001"), "pilot", "pilot"))[1] == []
        assert len((await rig.svc.start(ndr(2, phone="9000000002"), "pilot", "pilot"))[1]) == 1
    asyncio.run(go())

def test_tms_calls_give_up_before_the_customer_waits_too_long():
    from app.tms.transport import RateLimiter, Transport
    clock, calls = [0.0], []
    async def sleep(s): clock[0] += s
    def handler(req): calls.append(1); clock[0] += 3; return httpx.Response(500)
    t = Transport(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://tms"), RateLimiter(Store("sqlite://"), "t", 1000),
                  attempts=20, base=1, deadline=25, sleep=sleep, clock=lambda: clock[0])
    with pytest.raises(agent.TmsError) as e: asyncio.run(t.request("POST", "/x", idempotency_key="k"))
    assert e.value.status is None and 3 <= len(calls) <= 6 and clock[0] <= 25 + 3


# ---- several copies of the app at once, as on Vercel ----
def two_copies(tmp_path, ndrs, **chaos):
    """Two services with separate memory, one shared database and one TMS."""
    a = Rig(ndrs, **chaos)
    url = f"sqlite:///{(tmp_path / 'shared.db').as_posix()}"
    return a.tms, [Service(Store(url), a.svc.http) for _ in range(2)]

def test_two_copies_book_once(tmp_path):
    async def go():
        tms, (one, two) = two_copies(tmp_path, [ndr()], lose_rate=.3)
        cid, _ = await one.start(ndr(), "k", "eval")
        await one.receive(cid, f"{bookable()} evening")
        await asyncio.gather(one.receive(cid, "yes"), two.receive(cid, "yes"))
        for _ in range(3): await two.retry_pending()
        assert [a[1] for a in tms.applied] == ["reattempt"]
    asyncio.run(go())

def test_two_copies_share_the_rate_limit(tmp_path):
    from app.tms.transport import RateLimiter
    url, now, slept = f"sqlite:///{(tmp_path / 'r.db').as_posix()}", [0.0], []
    async def sleep(s): slept.append(s); now[0] += s
    async def go():
        copies = [RateLimiter(Store(url), "k", 30, 60, lambda: now[0], sleep) for _ in range(2)]
        for i in range(30): await copies[i % 2].acquire()
        assert not slept
        await copies[0].acquire()
        assert now[0] >= 60
    asyncio.run(go())

def test_webhook_and_poll_contact_a_customer_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TMS_API_KEY", "pilot")
    async def go():
        _, (one, two) = two_copies(tmp_path, [ndr()])
        await asyncio.gather(one.ingest(ndr()), two.ingest(ndr()))
        assert one.metrics()["contacted"] == 1
    asyncio.run(go())

def test_a_crashed_holder_does_not_block_a_chat_forever():
    async def go():
        store = Store("sqlite://")
        store._take("chat:x", "crashed", lease=-1)
        async with store.lock("chat:x", wait=1): assert not store._take("chat:x", "other", 10)
        assert store._take("chat:x", "other", 10)
    asyncio.run(go())

def test_cron_needs_its_secret(monkeypatch):
    async def go():
        rig = Rig([ndr()])
        assert (await rig.web.get("/api/cron/tick", headers={"Authorization": "Bearer "})).status_code == 401
        monkeypatch.setattr(config, "CRON_SECRET", "s3")
        assert (await rig.web.get("/api/cron/tick")).status_code == 401
        r = await rig.web.get("/api/cron/tick", headers={"Authorization": "Bearer s3"})
        assert r.json() == {"retry_pending": "ok", "remind_due": "ok"}
    asyncio.run(go())

def test_sign_in(monkeypatch):
    async def go():
        rig = Rig([ndr()])
        assert (await rig.web.get("/ops")).headers["location"] == "/login"
        assert (await rig.web.post("/api/login", json={"password": "no"})).status_code == 401
        assert (await rig.web.post("/api/login", json={"password": "pw"})).status_code == 200
        assert (await rig.web.get("/api/ops/metrics")).status_code == 200
        monkeypatch.setattr(config, "OPS_PASSWORD", "changed")
        assert (await rig.web.get("/api/ops/metrics")).status_code == 401
        monkeypatch.setattr(config, "OPS_PASSWORD", "")
        assert (await rig.web.post("/api/login", json={"password": ""})).status_code == 401
    asyncio.run(go())

def test_list_shows_last_message_and_quick_replies():
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start()
        assert (await rig.web.get(f"/api/chat/{cid}")).json()["quick"] == []
        await rig.say(cid, f"{bookable()} evening")
        assert (await rig.web.get(f"/api/chat/{cid}")).json()["quick"] == ["Yes", "No"]
        row = (await rig.web.get("/api/ops/conversations?channel=eval", auth=A)).json()["items"][0]
        assert row["name"] == "Asha Rao" and row["last"]["from"] == "agent" and "ndr" not in row
    asyncio.run(go())

def test_hook_responses_have_exactly_the_agreed_shape():
    async def go():
        rig = Rig([ndr()])
        r = (await rig.web.post("/api/eval/conversations", json={"awb": "A0", "tms_api_key": "k"})).json()
        assert set(r) == {"conversation_id", "messages"} and [set(m) for m in r["messages"]] == [{"text"}]
        r = (await rig.web.post(f"/api/eval/conversations/{r['conversation_id']}/messages", json={"text": "hello"})).json()
        assert set(r) == {"messages"} and [set(m) for m in r["messages"]] == [{"text"}]
    asyncio.run(go())

def test_customer_is_told_when_ops_books_and_only_once():
    async def go():
        rig = Rig([ndr()])
        cid = await rig.demo()
        p, day = f"/api/ops/conversations/{cid}", agent.valid_days(datetime.now(agent.IST))[-1]
        await rig.web.post(p + "/takeover", json={"human": True}, auth=A)
        for _ in range(2):
            assert (await rig.web.post(p + "/action", json={"action": "reattempt", "date": day.isoformat(), "slot": "evening"}, auth=A)).status_code == 200
        told = [m["text"] for m in (await rig.web.get(f"/api/chat/{cid}")).json()["messages"]][1:]
        assert len(told) == 1 and "evening" in told[0] and agent.fmt(day) in told[0]
        assert len(rig.tms.applied) == 1
    asyncio.run(go())

def test_no_message_when_the_tms_refuses_or_the_customer_opted_out():
    async def go():
        rig = Rig([ndr()], error_rate=1)
        cid = await rig.demo()
        p = f"/api/ops/conversations/{cid}/action"
        assert (await rig.web.post(p, json={"action": "prepaid"}, auth=A)).status_code == 502
        assert len((await rig.web.get(f"/api/chat/{cid}")).json()["messages"]) == 1
        rig = Rig([ndr()]); cid = await rig.demo(); await rig.say(cid, "STOP")
        assert (await rig.web.post(f"/api/ops/conversations/{cid}/action", json={"action": "rto"}, auth=A)).status_code == 200
        assert len((await rig.web.get(f"/api/chat/{cid}")).json()["messages"]) == 3   # opening, STOP, opted out
    asyncio.run(go())

def test_customer_is_told_when_a_later_retry_succeeds(monkeypatch):
    real = TmsClient.write
    async def applied_but_reply_lost(self, *a): await real(self, *a); raise service.TmsError("timed out")
    async def go():
        rig = Rig([ndr()])
        cid, _ = await rig.start()
        await rig.say(cid, f"{bookable()} evening")
        with monkeypatch.context() as m:
            m.setattr(TmsClient, "write", applied_but_reply_lost); await rig.say(cid, "yes")
        assert rig.svc.store.get(cid)["outcome"] == "handoff"
        before = len((await rig.web.get(f"/api/chat/{cid}")).json()["messages"])
        for _ in range(2): await rig.svc.retry_pending()
        told = (await rig.web.get(f"/api/chat/{cid}")).json()["messages"][before:]
        assert len(told) == 1 and "evening" in told[0]["text"] and len(rig.tms.applied) == 1
    asyncio.run(go())

@pytest.mark.parametrize("gap", [
    {"brand": "A Brand We Never Saw"}, {"brand": None}, {"reason_code": "SOMETHING_NEW"}, {"items": []}, {"items": None}, {"cod_amount": None},
    {"courier_remark": None, "attempt_no": None}, {"customer": {"name": ""}}, {"customer": {"name": "Ravi", "phone": None, "preferred_language": "te"}},
    {"address": {"line1": None, "city": "Hyderabad", "pincode": None}}])
def test_unfamiliar_datasets_still_work(gap):
    async def go():
        rig = Rig([ndr()])
        real = rig.svc.client
        def client(key):
            c = real(key); found = c.ndr
            async def patched(awb): return await found(awb) | gap
            c.ndr = patched
            return c
        rig.svc.client = client
        cid, first = await rig.start()
        assert first and "None" not in first[0]["text"]
        await rig.say(cid, f"{bookable()} evening"); await rig.say(cid, "yes")
        assert [a[1] for a in rig.tms.applied] == ["reattempt"]
        assert (await rig.web.get(f"/api/ops/conversations/{cid}", auth=A)).status_code == 200
    asyncio.run(go())

WHEN = {"en": "so when will i get my order ?", "hinglish": "mera order kab aayega?", "hi": "मेरा ऑर्डर कब आएगा?", "ta": "என் ஆர்டர் எப்போது வரும்?"}

@pytest.mark.parametrize("lang", WHEN)
def test_when_will_i_get_it(lang):
    async def go():
        rig = Rig([ndr(reason="ADDRESS_ISSUE", preferred_language=lang)]); cid, _ = await rig.start()
        await rig.say(cid, "Flat 9, New Road, near SBI ATM, 411001"); await rig.say(cid, "yes")
        [r] = await rig.say(cid, WHEN[lang])                      # nothing booked: say so and offer slots
        assert agent.say("not_booked", lang) in r and agent.fmt(agent.valid_days(datetime.now(agent.IST))[-1]) in r
        await rig.say(cid, f"{bookable()} evening"); await rig.say(cid, "yes")
        for q in (WHEN[lang], "huh"):
            [r] = await rig.say(cid, q)
            assert agent.SLOT["evening"][rig.svc.store.get(cid)["language"]] in r
        assert not rig.svc.store.get(cid)["needs_ops"]
        assert [a[1] for a in rig.tms.applied] == ["address", "reattempt"]
    asyncio.run(go())

def test_when_works_after_an_ops_booking_and_before_any_answer():
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo()
        assert "not booked yet" in (await rig.say(cid, "where is my order"))[0]
        day = agent.valid_days(datetime.now(agent.IST))[-1]
        await rig.web.post(f"/api/ops/conversations/{cid}/action", json={"action": "reattempt", "date": day.isoformat(), "slot": "morning"}, auth=A)
        assert agent.fmt(day) in (await rig.say(cid, "when will it come?"))[0]
        assert "support team" in (await rig.say(cid, "come on another day, tomorrow evening"))[0] or day == datetime.now(agent.IST).date() + timedelta(1)
    asyncio.run(go())

def test_silence_after_a_saved_change_keeps_the_rescue(monkeypatch):
    async def go():
        rig = Rig([ndr(reason="ADDRESS_ISSUE")]); cid, _ = await rig.start()
        for t in ("Flat 9, New Road, near SBI ATM, 411001", "yes", "when will it come?"): await rig.say(cid, t)
        monkeypatch.setattr(config, "REMINDER_MINUTES", -1)
        for _ in range(3): await rig.svc.remind_due()
        c = rig.svc.store.get(cid)
        assert (c["outcome"], c["stage"], c["needs_ops"]) == ("address_update", "closed", False)
    asyncio.run(go())

def test_brand_settings_saved_in_the_console_apply_to_the_next_message():
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo()
        b = {"name": "Plum", "tone": "warm", "allowed_actions": ["reattempt"], "languages": ["en"], "support": "1800 000 000"}
        assert (await rig.web.post("/api/ops/brands", json=b)).status_code == 401
        for bad in ({"allowed_actions": []}, {"tone": "rude"}, {"languages": ["fr"]}, {"support": "<b>x</b>"}):
            assert (await rig.web.post("/api/ops/brands", json=b | bad, auth=A)).status_code == 422
        for _ in range(2): assert (await rig.web.post("/api/ops/brands", json=b, auth=A)).status_code == 200
        assert next(x for x in (await rig.web.get("/api/ops/brands", auth=A)).json() if x["name"] == "Plum") == b
        [r] = await rig.say(cid, "cancel this order")            # returns are off for this brand now
        assert "1800 000 000" in r and not rig.tms.applied
    asyncio.run(go())

def test_reminder_button_sends_one_only():
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start(); p = f"/api/ops/conversations/{cid}"
        assert [(await rig.web.post(p + "/remind", auth=A)).status_code for _ in range(2)] == [200, 409]
        assert len((await rig.web.get(f"/api/chat/{cid}")).json()["messages"]) == 2
        assert (await rig.web.get(p, auth=A)).json()["reminded"]
    asyncio.run(go())

def test_sync_button_brings_new_shipments_and_respects_the_limit(monkeypatch):
    async def go():
        monkeypatch.setattr(config, "TMS_API_KEY", "pilot"); monkeypatch.setattr(config, "MAX_CONTACTS", 5)
        rig = Rig([ndr(i) for i in range(8)])
        r = [(await rig.web.post("/api/ops/sync", auth=A)).json() for _ in range(2)]
        assert [x["new"] for x in r] == [5, 0] and r[1]["full"]
        assert (await rig.web.get("/api/ops/metrics", auth=A)).json()["returns_avoided_inr"] == [0, 0]
    asyncio.run(go())

def test_quality_page_runs_samples_and_uploads():
    async def go():
        rig = Rig([])
        assert (await rig.web.get("/api/ops/evals")).status_code == 401
        r = (await rig.web.get("/api/ops/evals", auth=A)).json()
        assert r["passed"] == r["total"] == 300 and not any(r["safety"].values())
        post = lambda text: rig.web.post("/api/ops/evals", content=text.encode(), auth=A)
        wrong = {"customer_turns": ["tomorrow evening", "yes"], "gold": {"action": "rto"}}
        r = (await post(json.dumps(wrong))).json()
        assert (r["passed"], r["total"], r["misses"][0]["id"]) == (0, 1, "1")
        assert not r["cases"][0]["ok"] and [w for w, _ in r["cases"][0]["chat"]] == ["agent", "customer"] * 2 + ["agent"]
        same = (await post(open("evals/data/sample_conversations.jsonl", encoding="utf-8").read())).json()
        assert same["same_as_samples"] and len(same["cases"]) == 300 and not r["same_as_samples"]
        for bad in ("", "not json", "[1]", '{"gold":{}}', '{"awb":"A"}', '{"customer_turns":["x"],"gold":{"action":"dance"}}',
                    '{"customer_turns":["x"],"gold":{"action":"reattempt"}}', '{"customer_turns":[],"gold":{"action":"rto"}}'):
            x = await post(bad); assert x.status_code == 422 and x.json()["detail"], bad
    asyncio.run(go())

def test_a_console_visitor_cannot_change_a_test_hook_chat():
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start()
        rig.svc.save_brand("Plum", {"allowed_actions": ["rto"], "languages": ["ta"], "tone": "warm", "support": "x"})
        await rig.svc.takeover(cid, True)
        assert "evening" in (await rig.say(cid, f"{bookable()} evening"))[0]
        assert (await rig.say(cid, "yes"))[0].startswith("Done") and len(rig.tms.applied) == 1
        demo = await rig.demo()
        ids = {x["id"]: x for x in (await rig.web.get("/api/ops/conversations?channel=eval", auth=A)).json()["items"]}
        assert ids.keys() == {cid, demo} and ids[demo]["language"] == "ta"       # both are test runs; the demo uses the saved settings
    asyncio.run(go())

@pytest.mark.parametrize("reached", [False, True])
@pytest.mark.parametrize("first, then", [("reattempt", "rto"), ("rto", "reattempt")])
def test_the_latest_decision_cancels_an_unfinished_opposite_one(monkeypatch, first, then, reached):
    real = TmsClient.write
    async def no_answer(self, *a):
        if reached: await real(self, *a)
        raise service.TmsError("timed out")
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo()
        await rig.say(cid, f"{bookable()} evening" if first == "reattempt" else "cancel the order")
        with monkeypatch.context() as m:
            m.setattr(TmsClient, "write", no_answer); await rig.say(cid, "yes")
        payload = {"date": agent.valid_days(datetime.now(agent.IST))[-1].isoformat(), "slot": "evening"} if then == "reattempt" else {}
        r = await rig.web.post(f"/api/ops/conversations/{cid}/action", json={"action": then} | payload, auth=A)
        for _ in range(2): await rig.svc.retry_pending()
        c, applied = rig.svc.store.get(cid), [a[1] for a in rig.tms.applied]
        if first == "rto" and reached:                    # it is already on its way back: booking is refused, and we learn why
            assert r.status_code == 502 and applied == ["rto"] and c["outcome"] == "rto"
        else:
            assert r.status_code == 200 and applied == [first] * reached + [then] and c["outcome"] == then
            assert c["needs_ops"] == reached              # only then is there something to check
    asyncio.run(go())

def test_a_late_retry_does_not_book_a_slot_that_has_passed(monkeypatch):
    async def down(self, *a): raise service.TmsError("timed out")
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo(); await rig.say(cid, f"{bookable()} evening")
        with monkeypatch.context() as m: m.setattr(TmsClient, "write", down); await rig.say(cid, "yes")
        monkeypatch.setattr(agent, "bookable", lambda *a: False)
        await rig.svc.retry_pending()
        assert not rig.tms.applied and rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_no_blind_booking_when_the_shipment_cannot_be_read(monkeypatch):
    async def down(self, awb): raise service.TmsError("timed out")
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo(); await rig.say(cid, f"{bookable()} evening")
        with monkeypatch.context() as m:
            m.setattr(TmsClient, "shipment", down)
            assert "support team" in (await rig.say(cid, "yes"))[0] and not rig.tms.applied
        for _ in range(2): await rig.svc.retry_pending()  # reads first, then books, once
        assert [a[1] for a in rig.tms.applied] == ["reattempt"] and rig.svc.store.get(cid)["outcome"] == "reattempt"
    asyncio.run(go())

def test_ops_must_confirm_a_message_that_sounds_like_a_promise():
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo(); await rig.svc.takeover(cid, True)
        post = lambda **b: rig.web.post(f"/api/ops/conversations/{cid}/messages", json={"text": "We will refund you 50%"} | b, auth=A)
        assert [(await post()).status_code, (await post(sure=True)).status_code] == [428, 200]
        assert [e["data"].get("promise") for e in rig.svc.store.timeline(cid) if e["kind"] == "ops"] == [True]
    asyncio.run(go())

def test_numbers_count_every_message_and_handled_chats(monkeypatch):
    monkeypatch.setattr(config, "MESSAGE_INR", 1.0)
    async def go():
        rig = Rig([ndr(i) for i in range(2)])
        failed = datetime.now(agent.IST) - timedelta(minutes=20)
        one, _ = await rig.svc.start(ndr(0) | {"attempted_at": failed.isoformat()}, "k", "pilot")
        two, _ = await rig.svc.start(ndr(1), "k", "pilot")                   # no failure time: left out of that median
        for t in (f"{bookable()} evening", "yes"): await rig.svc.receive(one, t)
        await rig.svc.receive(two, "talk to a human")
        assert rig.svc.metrics()["resolved"] == 1
        await rig.svc.ops_action(two, "resolve", {})
        m = rig.svc.metrics()
        assert (m["resolved"], m["rescued"], m["inr_per_rescue"], m["median_minutes_to_contact"]) == (2, 1, 5.0, 20.0)   # 3 + 2 messages
    asyncio.run(go())

def test_waiting_for_the_shared_limit_is_bounded():
    from app.tms.transport import RateLimiter, Transport
    clock, slept, calls = [0.0], [], []
    async def sleep(s): slept.append(s); clock[0] += s
    async def go(age, window=60):
        clock[0], store = 100.0, Store("sqlite://")
        limiter = RateLimiter(store, "t", 1, window, lambda: clock[0], sleep)
        await limiter.acquire(); clock[0] += age
        t = Transport(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: calls.append(1) or httpx.Response(200)), base_url="http://tms"), limiter,
                      sleep=sleep, clock=lambda: clock[0])
        return await t.request("POST", "/x", idempotency_key="k")
    asyncio.run(go(1)); assert len(calls) == 1 and 58 < slept[0] < 60            # a used-up minute is worth waiting for
    with pytest.raises(agent.TmsError) as e: asyncio.run(go(1, window=120))
    assert e.value.status is None and len(calls) == 1 and len(slept) == 1        # too long: nothing sent, retried later

def test_a_429_from_the_tms_is_waited_out_not_a_failure():
    """The same key may be used outside this app, so the TMS can say "wait 40 s" when our own count is low."""
    from app.tms.transport import RateLimiter, Transport
    clock, calls = [100.0], []
    async def sleep(s): clock[0] += s
    def tms(r):
        calls.append(clock[0])
        return httpx.Response(200) if clock[0] >= 140 else httpx.Response(429, headers={"Retry-After": "40"})
    async def go(handler):
        limiter = RateLimiter(Store("sqlite://"), "t", 30, 60, lambda: clock[0], sleep)
        return await Transport(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://t"), limiter, sleep=sleep, clock=lambda: clock[0]).request("GET", "/x")
    assert asyncio.run(go(tms)).status_code == 200 and len(calls) == 2
    start = clock[0]
    with pytest.raises(agent.TmsError): asyncio.run(go(lambda r: httpx.Response(429, headers={"Retry-After": "40"})))
    assert clock[0] - start <= 90                                    # and never waits for ever

@pytest.mark.parametrize("lost", [False, True])
def test_booking_the_same_slot_again_after_a_return_is_refused(lost):
    """The TMS would replay its old "booked" answer, so our console must not believe it."""
    async def go():
        rig = Rig([ndr()], lose_rate=1 if lost else 0); cid = await rig.demo()
        day = agent.valid_days(datetime.now(agent.IST))[-1]; book = {"date": day.isoformat(), "slot": "evening"}
        for action, payload in (("reattempt", book), ("rto", {})):
            try: await rig.svc.ops_action(cid, action, payload)
            except agent.TmsError: pass
        assert rig.tms.ships["A0"]["status"] == "RTO_CONFIRMED"
        with pytest.raises(agent.TmsError, match="going back"): await rig.svc.ops_action(cid, "reattempt", book)
        assert rig.svc.store.get(cid)["outcome"] != "reattempt"
    asyncio.run(go())

def test_the_desk_cannot_change_a_test_hook_chat():
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start()
        assert (await rig.web.post(f"/api/ops/conversations/{cid}/action", json={"action": "resolve"}, auth=A)).status_code == 422
        await rig.say(cid, f"{bookable()} evening"); await rig.say(cid, "yes")
        assert len(rig.tms.applied) == 1
    asyncio.run(go())

@pytest.mark.parametrize("before, late, want", [
    ([], [f"{bookable()} evening", "yes"], ["reattempt"]),
    ([f"{bookable()} evening"], ["yes"], []),                    # an old question is read back again first
    ([f"{bookable()} evening"], ["yes", "yes"], ["reattempt"]),
    ([], ["I want a person to call me"], []), ([], ["STOP"], ["opt_out"]),
])
def test_a_reply_after_the_reminder_reopens_the_chat(monkeypatch, before, late, want):
    async def go():
        rig = Rig([ndr()]); cid, _ = await rig.start(); store = rig.svc.store
        for t in before: await rig.say(cid, t)
        monkeypatch.setattr(config, "REMINDER_MINUTES", -1)
        for _ in range(2): await rig.svc.remind_due()
        assert store.get(cid)["outcome"] == "no_reply" and store.get(cid)["needs_ops"]
        for t in late: await rig.say(cid, t)
        conv = store.get(cid)
        assert [e["data"]["action"] for e in store.timeline(cid) if e["kind"] == "tms_ok"] == want
        assert conv["needs_ops"] == ("person" in late[0]) and bool(conv["resolved_at"]) == bool(want)
    asyncio.run(go())

def test_a_reply_after_the_desk_resolved_it_goes_to_the_desk(monkeypatch):
    async def go():
        rig = Rig([ndr()]); cid = await rig.demo()
        monkeypatch.setattr(config, "REMINDER_MINUTES", -1); monkeypatch.setattr("app.voice.RING_SECONDS", -1)
        for _ in range(3): await rig.svc.remind_due()          # reminder, call, desk
        assert rig.svc.store.get(cid)["outcome"] == "no_reply"
        await rig.svc.ops_action(cid, "resolve", {})
        await rig.svc.receive(cid, f"{bookable()} evening"); await rig.svc.receive(cid, "yes")
        assert not rig.tms.applied and rig.svc.store.get(cid)["needs_ops"]
    asyncio.run(go())

def test_an_empty_or_broken_key_is_refused_at_once():
    async def go():
        rig = Rig([ndr()])
        for key in ("", "a b", "k\n"): assert (await rig.web.post("/api/eval/conversations", json={"awb": "A0", "tms_api_key": key})).status_code == 422
    asyncio.run(go())

def test_an_open_console_needs_no_sign_in(monkeypatch):
    async def go():
        rig = Rig([ndr()])
        assert (await rig.web.get("/api/ops/metrics")).status_code == 401      # closed unless it is switched on
        monkeypatch.setattr(config, "OPEN_CONSOLE", True)
        assert (await rig.web.get("/api/ops/metrics")).status_code == 200
        page = await rig.web.get("/ops")
        assert page.status_code == 200 and 'id="logout" hidden' in page.text
        assert (await rig.web.get("/login")).headers["location"] == "/ops"
    asyncio.run(go())
