"""Orchestrator: joins NDR events, the agent, the TMS and the store."""
import asyncio
import hashlib
import logging
from dataclasses import asdict
from datetime import datetime
from statistics import median

import httpx
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from . import agent, config, voice
from .agent import IST, State, TmsError
from .nlu import PROMISE, understand
from .store import Store, brands as B, conversations as C, events as E, optouts, ts, writes as W
from .tms.client import TmsClient

log = logging.getLogger("ndr")
RESCUED = ("reattempt", "address_update", "prepaid")
TESTS = ("eval", "demo")      # channels shown as "Test runs": the test hooks, and "New test shipment" in the console
# What each decision cancels, if it was still waiting to be retried.
CONTRADICTS = {"rto": ("reattempt", "address_update", "prepaid"), "reattempt": ("rto",)}
EVENT = {"reattempt": "REATTEMPT_SCHEDULED", "rto": "RTO_CONFIRMED", "address_update": "ADDRESS_UPDATED", "prepaid": "PAYMENT_LINK_SENT"}


def complete(ndr: dict) -> dict:
    """Fill gaps, so a dataset with missing or null fields still gets a conversation."""
    n = {k: v for k, v in ndr.items() if v is not None}
    c, a = n.get("customer") or {}, n.get("address") or {}
    return n | {"ndr_id": n.get("ndr_id") or n["awb"], "brand": n.get("brand") or "your seller",
                "reason_code": n.get("reason_code") or "CUSTOMER_NOT_REACHABLE", "cod_amount": n.get("cod_amount", 0),
                "customer": c | {"name": (c.get("name") or "").strip() or "Customer", "phone": c.get("phone") or ""},
                "address": a | {k: a.get(k) or "" for k in ("line1", "city", "pincode")}}


class Unsure(Exception):
    """An ops message that needs a second, deliberate click."""


def digest(*parts: str) -> str: return hashlib.sha256("|".join(parts).encode()).hexdigest()


def failed_at(ndr: dict) -> float | None:
    """When the delivery failed, if the TMS said so in a form we can read."""
    try: return datetime.fromisoformat(ndr["attempted_at"]).timestamp()
    except (KeyError, TypeError, ValueError): return None


def verdict(now: dict, action: str, payload: dict) -> str | None:
    """Compare a change with what the TMS holds: already the "same", a "conflict", or None (safe to send)."""
    if now["status"] == "RTO_CONFIRMED": return "same" if action == "rto" else "conflict"
    if action == "reattempt" and EVENT[action] in now["since"]:
        return "same" if now["next"] == {"date": payload.get("date"), "slot": payload.get("slot")} else "conflict"
    return None


class Service:
    def __init__(self, store: Store, http: httpx.AsyncClient, llm=None):
        self.store, self.http, self.llm = store, http, llm

    def client(self, api_key: str) -> TmsClient: return TmsClient(api_key, self.http, self.store)
    def tms(self, conv: dict) -> TmsClient: return self.client(conv["tms_api_key"] or config.TMS_API_KEY)
    def chat(self, cid: str): return self.store.lock(f"chat:{cid}")   # one message at a time per chat

    # ---- brand settings: defaults, then brands.json, then what ops saved in the console ----
    def brand(self, name: str, channel: str = "pilot") -> dict:
        """The test hooks always get the shipped settings: the demo console is public, and an edit
        there must not change what an automated test sees."""
        saved = channel != "eval" and self.store.one(sa.select(B.c.settings).where(B.c.name == name))
        return agent.DEFAULT_BRAND | config.BRANDS.get(name, {}) | (saved["settings"] if saved else {})

    def save_brand(self, name: str, settings: dict):
        if self.store.run(B.update().where(B.c.name == name).values(settings=settings)): return
        try: self.store.run(B.insert().values(name=name, settings=settings))
        except IntegrityError: self.store.run(B.update().where(B.c.name == name).values(settings=settings))

    # ---- conversations ----
    async def start(self, ndr: dict, api_key: str, channel: str) -> tuple[str, list[str]]:
        ndr, tenant = complete(ndr), digest(api_key)[:16]
        base = dict(channel=channel, tenant=tenant, tms_api_key=api_key if channel == "eval" else None,
                    awb=ndr["awb"], ndr_id=ndr["ndr_id"], brand=ndr["brand"], reason=ndr["reason_code"], ndr=ndr)
        # Only our own list: the NDR feed has no opt-out flag, and reading every shipment
        # to find one would spend the 30-a-minute quota that live chats need.
        if self.opted_out(tenant, ndr, channel):
            s = State(language="en", stage="closed", outcome="opt_out")
            cid = self.store.create(state=asdict(s), stage="closed", outcome="opt_out", language="en", needs_ops=False, **base)
            self.store.event(cid, "skipped", why="customer opted out earlier")
            return cid, []
        s, text = agent.open_conversation(ndr, self.brand(ndr["brand"], channel))
        cid = self.store.create(state=asdict(s), stage=s.stage, language=s.language, needs_ops=False, **base)
        self.store.event(cid, "ndr", reason=ndr["reason_code"], remark=ndr.get("courier_remark"), attempt=ndr.get("attempt_no"))
        self.store.event(cid, "agent", text=text)
        return cid, [text]

    async def receive(self, cid: str, text: str) -> list[str]:
        async with self.chat(cid): return await self._receive(self.store.get(cid), text)

    async def _receive(self, conv: dict, text: str, **how) -> list[str]:
        cid = conv["id"]
        self.store.event(cid, "customer", text=text, **how)
        self.store.update(cid, replied=True)
        s = State(**conv["state"])
        # Opt-out is honoured even while a human is driving.
        stop = "opt_out" in understand(text, datetime.now(IST).date()).intents
        # A takeover silences the agent, except in a test-hook chat: the caller is waiting for the reply.
        # A key on a call is the agent's own question being answered.
        if conv["mode"] == "human" and conv["channel"] != "eval" and not stop and "key" not in how: return []
        rules = self.brand(conv["brand"], conv["channel"])   # a change in the console applies from the next message
        s.allowed, s.languages, s.tone, s.support = (rules[k] for k in ("allowed_actions", "languages", "tone", "support"))
        if s.outcome == "no_reply" and not conv["resolved_at"]:      # a late answer, and the desk has not dealt with it
            s.stage, s.outcome, s.needs_ops = "open", None, False
        s.recall = False
        calls, done, port = s.llm_calls, len(s.written), Port(self, conv)
        replies = await agent.handle(s, text, conv["ndr"], port, self.llm, datetime.now(IST))
        if "key" in how and len(s.written) > done: s.needs_ops = False      # the call settled what the desk was waiting for
        s.needs_ops |= port.check
        if s.llm_calls > calls: self.store.event(cid, "llm", note="masked message classified by LLM")
        if s.outcome == "opt_out": self._opt_out(conv)
        for r in replies: self.store.event(cid, "agent", text=r)
        self._save(conv, s)
        return replies

    def _save(self, conv: dict, s: State, handled: bool = False):
        v = dict(state=asdict(s), stage=s.stage, outcome=s.outcome, language=s.language, needs_ops=s.needs_ops)
        done = handled or s.outcome not in ("handoff", "no_reply", "abuse")      # those three wait for a person
        if s.stage == "closed" and done and not conv["resolved_at"]: v["resolved_at"] = ts()
        if s.outcome and s.outcome != conv["outcome"]: self.store.event(conv["id"], "outcome", outcome=s.outcome, needs_ops=s.needs_ops)
        self.store.update(conv["id"], **v)

    # ---- the voice call ----
    def call_blocked(self, conv: dict, s: State) -> str | None:
        """Why this customer cannot be called now."""
        if conv["channel"] == "eval": return "This chat belongs to an automated test. Use New test shipment instead"
        if s.outcome == "opt_out" or self.opted_out(conv["tenant"], conv["ndr"], conv["channel"]): return "Customer opted out"
        if self.calling(s): return "A call is already in progress"
        if s.unanswered >= voice.MAX_UNANSWERED: return f"The last {s.unanswered} calls were not answered"
        if conv["channel"] == "pilot" and datetime.now(IST).hour not in voice.HOURS: return "Customers are called only between 9 am and 9 pm"

    @staticmethod
    def calling(s: State) -> bool:
        return s.call == "answered" and ts() - s.called_at < 600 or s.call == "ringing" and ts() - s.called_at < voice.RING_SECONDS

    def _call(self, conv: dict, s: State, status: str, **how):
        s.call = status
        self.store.event(conv["id"], "call", status=status, **how)
        self._save(conv, s)

    def _ring(self, conv: dict, s: State, by: str):
        s.called_at, s.calls, s.unanswered = ts(), s.calls + 1, s.unanswered + 1
        self._call(conv, s, "ringing", by=by)

    async def call_now(self, cid: str):
        async with self.chat(cid):
            conv = self.store.get(cid); s = State(**conv["state"])
            if why := self.call_blocked(conv, s): raise PermissionError(why)
            self._ring(conv, s, "ops")

    def call_view(self, conv: dict) -> dict | None:
        """What the customer's page shows of the call. `step` changes after every message."""
        s = State(**conv["state"])
        if not self.calling(s): return None
        if s.call == "ringing": return {"status": "ringing", "id": s.calls, "voice": s.language}
        return {"status": "answered", "id": s.calls, "step": self.store.last_event(conv["id"])} | voice.script(s, conv["ndr"], datetime.now(IST))

    async def call_status(self, cid: str, status: str):
        """The customer answers, declines, misses or ends our call, or calls us."""
        async with self.chat(cid):
            conv = self.store.get(cid); s = State(**conv["state"])
            if status == "dialled":
                if not self.can_call(conv) or self.calling(s): return
                s.called_at, s.calls = ts(), s.calls + 1
            elif s.call not in ("ringing", "answered") or (status == "ended") != (s.call == "answered"): return
            if status in ("answered", "dialled"):
                s.unanswered, s.recall = 0, bool({"reattempt", "rto"} & {*s.written})
                # A chat that ended without an answer starts again. The desk keeps it until something is saved.
                if s.outcome in ("no_reply", "handoff", "abuse") and not s.recall: s.stage, s.outcome, s.confused = "open", None, 0
            self._call(conv, s, "answered" if status == "dialled" else status, **({"by": "customer"} if status == "dialled" else {}))

    def can_call(self, conv: dict) -> bool:
        """Can the customer call us? Yes, unless they asked us to stop."""
        return conv["outcome"] != "opt_out" and not self.opted_out(conv["tenant"], conv["ndr"], conv["channel"])

    async def press(self, cid: str, key: str, step: int):
        """A key during the call. It must answer the question that was asked last: "1" picks a slot and then
        means yes, so a double tap would otherwise confirm something nobody has heard yet."""
        async with self.chat(cid):
            conv = self.store.get(cid); s = State(**conv["state"])
            if not self.calling(s) or s.call != "answered" or step != self.store.last_event(cid): return
            if text := voice.message(s, conv["ndr"], datetime.now(IST), key): await self._receive(conv, text, key=key)

    # ---- opt-out ----
    @staticmethod
    def _who(tenant: str, ndr: dict, channel: str) -> str:
        """Pilot: per customer (phone), as Legal asked. Automated tests: per shipment,
        as the TMS models it. The sandbox gives every generated test NDR the same
        phone number, so a per-phone rule would let one test's STOP silence the rest."""
        if channel in TESTS: return digest(tenant, "awb", ndr["awb"])
        return digest(tenant, ndr["customer"].get("phone") or ndr["awb"])

    def opted_out(self, tenant: str, ndr: dict, channel: str) -> bool:
        return bool(self.store.one(sa.select(optouts).where(optouts.c.who == self._who(tenant, ndr, channel))))

    def _opt_out(self, conv):
        try: self.store.run(optouts.insert().values(who=self._who(conv["tenant"], conv["ndr"], conv["channel"]), at=ts()))
        except IntegrityError: pass

    # ---- write-back ----
    async def write(self, conv: dict, action: str, payload: dict, by: str = "agent") -> bool:
        """Record the intent first, then call the TMS with a key derived from it.
        Returns True when a person should check the shipment afterwards."""
        cid, who = conv["id"], (W.c.tenant == conv["tenant"], W.c.ndr_id == conv["ndr_id"], W.c.action == action)
        key = digest(conv["tenant"], conv["ndr_id"], action, repr(sorted(payload.items())))
        row = self.store.one(sa.select(W).where(*who))
        if row and row["status"] == "rejected":      # definitely not applied: a new attempt is safe
            self.store.run(W.delete().where(W.c.key == row["key"])); row = None
        if row and row["key"] != key:
            self.store.event(cid, "tms_blocked", action=action, why="a different one is already recorded for this NDR")
            raise TmsError("already written", 409)
        if row and row["status"] == "done" and not self._undone(conv, action): return False
        now = seen = None
        if action in ("reattempt", "rto"):
            # Read the shipment before a booking or return. Our database can be lost, ops can act
            # outside it, and a repeated key only replays an old answer. The TMS decides.
            try: now = await self._tms_state(conv)
            except TmsError as e: unread = str(e)
            seen = now and verdict(now, action, payload)
            if seen == "conflict":
                self.store.event(cid, "tms_blocked", action=action, why="the TMS already has a different one for this NDR")
                raise TmsError("the order is already going back to the seller" if now["status"] == "RTO_CONFIRMED" else "a different slot is already booked", 409)
        status = "done" if seen == "same" else "pending"
        if row: self.store.run(W.update().where(W.c.key == key).values(status=status))
        else:
            values = dict(key=key, tenant=conv["tenant"], ndr_id=conv["ndr_id"], action=action,
                          conversation_id=cid, payload=payload, status=status)
            try: self.store.run(W.insert().values(**values))
            except IntegrityError: raise TmsError("concurrent write", 409)
        check = self._supersede(conv, action, now)
        if seen == "same":
            self.store.event(cid, "tms_ok", action=action, payload=payload, by="already in TMS")
            return check
        if action in ("reattempt", "rto") and not now:      # do not book blind: the retry reads first
            self.store.event(cid, "tms_failed", action=action, why=f"could not read the shipment first: {unread}", will_retry=True)
            raise TmsError("could not read the shipment first, will retry")
        await self._send(conv, key, action, payload, by)
        return check

    def _undone(self, conv: dict, action: str) -> bool:
        """An opposite change was saved too, so our "done" may no longer be what the TMS holds."""
        return bool(self.store.one(sa.select(W.c.key).where(W.c.tenant == conv["tenant"], W.c.ndr_id == conv["ndr_id"], W.c.status == "done",
                                                            W.c.action.in_({"rto": ("reattempt",), "reattempt": ("rto",)}.get(action, ())))))

    async def _tms_state(self, conv: dict) -> dict:
        """What the TMS holds now, and what happened since the last failed delivery."""
        sh = await self.tms(conv).shipment(conv["awb"])
        events = [e.get("event") for e in sh.get("timeline") or []]
        failed = max((i for i, e in enumerate(events) if e == "DELIVERY_FAILED"), default=-1)
        return {"status": sh.get("status"), "since": events[failed + 1:], "next": sh.get("next_attempt")}

    def _supersede(self, conv: dict, action: str, now: dict | None) -> bool:
        """The latest decision wins: an unfinished write that contradicts it must never be retried.
        Its first call may still have reached the TMS. True unless the TMS shows that it did not."""
        rows = self.store.run(sa.select(W).where(W.c.tenant == conv["tenant"], W.c.ndr_id == conv["ndr_id"],
                                                 W.c.status == "pending", W.c.action.in_(CONTRADICTS.get(action, ()))))
        landed = False
        for w in rows:
            self.store.run(W.update().where(W.c.key == w["key"]).values(status="superseded"))
            reached = not now or EVENT[w["action"]] in now["since"]
            self.store.event(conv["id"], "tms_dropped", action=w["action"], by=action, reached=reached)
            landed |= reached
        return landed

    async def _send(self, conv, key, action, payload, by):
        try: await self.tms(conv).write(action, conv["ndr"], payload, key)
        except TmsError as e:
            if e.status: self.store.run(W.update().where(W.c.key == key).values(status="rejected"))
            self.store.event(conv["id"], "tms_failed", action=action, why=str(e), will_retry=not e.status)
            raise
        self.store.run(W.update().where(W.c.key == key).values(status="done"))
        self.store.event(conv["id"], "tms_ok", action=action, payload=payload, by=by)

    async def retry_pending(self):
        """Outcome unknown after all retries: try again later with the same key."""
        for w in self.store.run(sa.select(W).where(W.c.status == "pending")):
            async with self.chat(w["conversation_id"]):
                row = self.store.one(sa.select(W).where(W.c.key == w["key"]))
                if not row or row["status"] != "pending": continue
                conv = self.store.get(w["conversation_id"])
                try:
                    # Things may have changed since the first call, so look before sending it again.
                    seen = verdict(await self._tms_state(conv), w["action"], w["payload"]) if w["action"] != "opt_out" else None
                    late = w["action"] == "reattempt" and not agent.bookable({"day": w["payload"]["date"], "slot": w["payload"]["slot"]}, datetime.now(IST))
                    if seen == "conflict" or (late and seen != "same"):
                        self.store.run(W.update().where(W.c.key == w["key"]).values(status="superseded"))
                        self.store.event(conv["id"], "tms_blocked", action=w["action"], why="the slot has passed" if late else "the shipment has changed since")
                        self.store.update(conv["id"], needs_ops=True, state=conv["state"] | {"needs_ops": True})
                        continue
                    if seen == "same":
                        self.store.run(W.update().where(W.c.key == w["key"]).values(status="done"))
                        self.store.event(conv["id"], "tms_ok", action=w["action"], payload=w["payload"], by="already in TMS")
                    else: await self._send(conv, w["key"], w["action"], w["payload"], "retry")
                except TmsError: continue
                if conv["outcome"] in (None, "handoff", "no_reply"):
                    s = State(**conv["state"])
                    s.stage, s.outcome = "closed", w["action"]; s.written.append(w["action"])
                    self._booked(s, w["action"], w["payload"])
                    self._confirm(conv, w["action"], w["payload"])
                    self._save(conv, s)      # needs_ops stays on: the customer was told a person would call

    @staticmethod
    def _booked(s: State, action: str, payload: dict):
        """Remember the slot, so "when will it come?" can be answered later."""
        if action == "reattempt": s.draft |= {"day": payload["date"], "slot": payload["slot"]}

    def _confirm(self, conv: dict, action: str, payload: dict):
        """Tell the customer about a change they did not see happen in the chat."""
        if self.opted_out(conv["tenant"], conv["ndr"], conv["channel"]): return
        self.store.event(conv["id"], "agent", text=agent.confirmation(action, payload, conv["language"]))

    # ---- ops ----
    async def takeover(self, cid: str, human: bool):
        async with self.chat(cid):              # waits for a reply in progress
            conv = self.store.get(cid); s = State(**conv["state"])
            if human and self.calling(s): self._call(conv, s, "ended")
            self.store.update(cid, mode="human" if human else "bot")
            self.store.event(cid, "takeover" if human else "release")

    async def ops_message(self, cid: str, text: str, sure: bool = False):
        promise = bool(PROMISE.search(text))
        if promise and not sure: raise Unsure("This mentions a refund, discount or free delivery, which only the brand can promise")
        async with self.chat(cid):
            conv = self.store.get(cid)
            if self.opted_out(conv["tenant"], conv["ndr"], conv["channel"]): raise PermissionError("Customer opted out")
            if conv["mode"] != "human":
                if conv["stage"] != "closed" and not conv["needs_ops"]: raise PermissionError("Take over first")
                self.store.update(cid, mode="human"); self.store.event(cid, "takeover")      # the agent has stopped, so nobody is interrupted
            self.store.event(cid, "ops", text=text, **({"promise": True} if promise else {}))
            self.store.update(cid)

    async def ops_action(self, cid: str, action: str, payload: dict):
        async with self.chat(cid):
            conv = self.store.get(cid)
            if conv["channel"] == "eval": raise ValueError("This chat belongs to an automated test, so the desk cannot change it. Use New test shipment instead")
            if action == "reattempt":
                if payload.get("date") not in [d.isoformat() for d in agent.valid_days(datetime.now(IST))] or payload.get("slot") not in agent.SLOT_CUTOFF:
                    raise ValueError("Pick today to 3 days ahead, not a Sunday, and a slot")
            check = action != "resolve" and await self.write(conv, action, payload, by="ops")
            s = State(**conv["state"])
            s.stage, s.needs_ops = "closed", check       # stays on when an earlier, opposite call may have reached the TMS
            if action != "resolve":
                if action not in s.written: self._confirm(conv, action, payload)   # a second click sends nothing
                s.outcome = action; s.written.append(action)
                self._booked(s, action, payload)
            self.store.event(cid, "ops_resolved", action=action)
            self._save(conv, s, handled=True)

    # ---- background ----
    async def ingest(self, ndr: dict):
        tenant = digest(config.TMS_API_KEY)[:16]
        pilot = (C.c.channel == "pilot", C.c.tenant == tenant)
        known = sa.select(C.c.id).where(*pilot, C.c.ndr_id == ndr["ndr_id"])
        if self.store.one(known) or self._full(): return
        async with self.store.lock(f"ndr:{tenant}:{ndr['ndr_id']}"):   # webhook and poll may bring the same one
            if not self.store.one(known): await self.start(ndr, config.TMS_API_KEY, "pilot")

    def _full(self) -> bool:
        tenant = digest(config.TMS_API_KEY)[:16]
        q = sa.select(sa.func.count().label("n")).where(C.c.channel == "pilot", C.c.tenant == tenant)
        return self.store.one(q)["n"] >= config.MAX_CONTACTS

    async def poll(self):
        if self._full(): return      # do not spend the TMS quota on NDRs we will not contact
        async for ndr in self.client(config.TMS_API_KEY).open_ndrs(pause=4):
            await self.ingest(ndr)
            if self._full(): return

    async def sync(self, seconds: float = 50) -> dict:
        """The console's button: poll now, for a bounded time. The schedule does the rest."""
        count = sa.select(sa.func.count().label("n")).where(C.c.channel == "pilot")
        before, finished = self.store.one(count)["n"], True
        try:
            async with asyncio.timeout(seconds): await self.poll()
        except TimeoutError: finished = False
        return {"new": self.store.one(count)["n"] - before, "finished": finished, "full": self._full(), "limit": config.MAX_CONTACTS}

    async def remind_now(self, cid: str):
        async with self.chat(cid):
            conv = self.store.get(cid); s = State(**conv["state"])
            if conv["stage"] == "closed" or conv["mode"] != "bot": raise PermissionError("This chat is not waiting for the customer")
            if s.reminded: raise PermissionError("The one reminder was already sent")
            if self.opted_out(conv["tenant"], conv["ndr"], conv["channel"]): raise PermissionError("Customer opted out")
            self.store.event(cid, "agent", text=agent.remind(s, conv["ndr"]), reminder=True)
            self._save(conv, s)

    async def remind_due(self):
        """Silence brings one reminder, then one call, then the ops desk."""
        due = lambda s: ts() - (voice.RING_SECONDS if s["reminded"] and s.get("call") in ("ringing", "missed", "declined") else config.REMINDER_MINUTES * 60)
        for row in self.store.run(sa.select(C.c.id, C.c.state, C.c.updated_at).where(C.c.stage != "closed", C.c.mode == "bot")):
            if row["updated_at"] >= due(row["state"]): continue
            async with self.chat(row["id"]):
                conv = self.store.get(row["id"])
                if conv["stage"] == "closed" or conv["mode"] != "bot" or conv["updated_at"] >= due(conv["state"]): continue
                if self.opted_out(conv["tenant"], conv["ndr"], conv["channel"]): continue
                s = State(**conv["state"])
                if s.reminded and not s.calls and not s.written and conv["channel"] != "eval":
                    if not self.call_blocked(conv, s): self._ring(conv, s, "agent")
                    continue                                    # at night, the call waits for the morning
                if s.call == "ringing": self._call(conv, s, "missed")
                text = agent.remind(s, conv["ndr"])
                if text: self.store.event(conv["id"], "agent", text=text, reminder=True)
                self._save(conv, s)

    # ---- metrics ----
    def metrics(self) -> dict:
        rows = self.store.run(sa.select(C.c.outcome, C.c.replied, C.c.needs_ops, C.c.created_at, C.c.resolved_at, C.c.reason, C.c.state, C.c.ndr)
                              .where(C.c.channel == "pilot"))
        rows = [r for r in rows if r["outcome"] != "opt_out" or r["replied"]]
        n, saved = len(rows), sum(r["outcome"] in RESCUED for r in rows)
        times = [r["resolved_at"] - r["created_at"] for r in rows if r["resolved_at"]]
        waits = [r["created_at"] - at for r in rows if (at := failed_at(r["ndr"])) and at <= r["created_at"]]
        sent = self.store.one(sa.select(sa.func.count().label("n")).select_from(E.join(C, C.c.id == E.c.conversation_id))
                              .where(C.c.channel == "pilot", E.c.kind.in_(("agent", "ops"))))["n"]
        tin, tout = (sum(r["state"]["llm_tokens"][k] for r in rows) for k in (0, 1))
        cost = (tin * config.USD_IN + tout * config.USD_OUT) / 1e6 * config.USD_INR + sent * config.MESSAGE_INR
        by, outcomes = {}, {}
        for r in rows:
            b = by.setdefault(r["reason"], [0, 0]); b[0] += 1; b[1] += r["outcome"] in RESCUED
            outcomes[r["outcome"] or "open"] = outcomes.get(r["outcome"] or "open", 0) + 1
        return {"contacted": n, "replied": sum(r["replied"] for r in rows), "resolved": len(times), "rescued": saved,
                "rescued_pct": round(100 * saved / n, 1) if n else None, "needs_ops": sum(r["needs_ops"] for r in rows),
                "median_minutes_to_resolve": round(median(times) / 60, 1) if times else None,
                "median_minutes_to_contact": round(median(waits) / 60, 1) if waits else None,
                "inr_per_rescue": round(cost / saved, 2) if saved and cost else None, "message_inr": config.MESSAGE_INR, "by_reason": by, "outcomes": outcomes,
                "returns_avoided_inr": [saved * x for x in config.RTO_INR]}


class Port:
    """What the agent may ask of the TMS, bound to one conversation."""
    def __init__(self, service: Service, conv: dict): self.service, self.conv, self.check = service, conv, False
    async def pincode_ok(self, pincode: str) -> bool:
        ok = await self.service.tms(self.conv).pincode_ok(pincode)
        self.service.store.event(self.conv["id"], "pincode_check", pincode=pincode, serviceable=ok)
        return ok
    async def write(self, action: str, ndr: dict, payload: dict): self.check |= await self.service.write(self.conv, action, payload)
