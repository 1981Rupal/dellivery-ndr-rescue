"""Orchestrator: joins NDR events, the agent, the TMS and the store."""
import asyncio
import hashlib
import logging
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from statistics import median

import httpx
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from . import agent, config
from .agent import IST, State, TmsError
from .store import Store, conversations as C, optouts, ts, writes as W
from .tms.client import TmsClient

log = logging.getLogger("ndr")
RESCUED = ("reattempt", "address_update", "prepaid")


def digest(*parts: str) -> str: return hashlib.sha256("|".join(parts).encode()).hexdigest()


class Service:
    def __init__(self, store: Store, http: httpx.AsyncClient, llm=None):
        self.store, self.http, self.llm = store, http, llm
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)  # one message at a time per chat

    def tms(self, conv: dict) -> TmsClient: return TmsClient(conv["tms_api_key"] or config.TMS_API_KEY, self.http)

    # ---- conversations ----
    async def start(self, ndr: dict, api_key: str, channel: str) -> tuple[str, list[str]]:
        tenant = digest(api_key)[:16]
        base = dict(channel=channel, tenant=tenant, tms_api_key=api_key if channel == "eval" else None,
                    awb=ndr["awb"], ndr_id=ndr["ndr_id"], brand=ndr["brand"], reason=ndr["reason_code"], ndr=ndr)
        if self.opted_out(tenant, ndr):
            s = State(language="en", stage="closed", outcome="opt_out")
            cid = self.store.create(state=asdict(s), stage="closed", outcome="opt_out", language="en", needs_ops=False, **base)
            self.store.event(cid, "skipped", why="customer opted out earlier")
            return cid, []
        s, text = agent.open_conversation(ndr, config.BRANDS.get(ndr["brand"]))
        cid = self.store.create(state=asdict(s), stage=s.stage, language=s.language, needs_ops=False, **base)
        self.store.event(cid, "ndr", reason=ndr["reason_code"], remark=ndr.get("courier_remark"), attempt=ndr.get("attempt_no"))
        self.store.event(cid, "agent", text=text)
        return cid, [text]

    async def receive(self, cid: str, text: str) -> list[str]:
        async with self.locks[cid]:
            conv = self.store.get(cid)
            self.store.event(cid, "customer", text=text)
            self.store.update(cid, replied=True)
            s = State(**conv["state"])
            # Opt-out is honoured even while a human is driving.
            from .nlu import understand
            stop = "opt_out" in understand(text, datetime.now(IST).date()).intents
            if conv["mode"] == "human" and not stop: return []
            calls = s.llm_calls
            replies = await agent.handle(s, text, conv["ndr"], Port(self, conv), self.llm, datetime.now(IST))
            if s.llm_calls > calls: self.store.event(cid, "llm", note="masked message classified by LLM")
            if s.outcome == "opt_out": self._opt_out(conv)
            for r in replies: self.store.event(cid, "agent", text=r)
            self._save(conv, s)
            return replies

    def _save(self, conv: dict, s: State):
        v = dict(state=asdict(s), stage=s.stage, outcome=s.outcome, language=s.language, needs_ops=s.needs_ops)
        if s.stage == "closed" and s.outcome not in ("handoff", "no_reply", "abuse") and not conv["resolved_at"]: v["resolved_at"] = ts()
        if s.outcome != conv["outcome"]: self.store.event(conv["id"], "outcome", outcome=s.outcome, needs_ops=s.needs_ops)
        self.store.update(conv["id"], **v)

    # ---- opt-out ----
    def _who(self, tenant, ndr): return digest(tenant, ndr["customer"].get("phone") or ndr["awb"])
    def opted_out(self, tenant, ndr) -> bool:
        return bool(self.store.one(sa.select(optouts).where(optouts.c.who == self._who(tenant, ndr))))
    def _opt_out(self, conv):
        try: self.store.run(optouts.insert().values(who=self._who(conv["tenant"], conv["ndr"]), at=ts()))
        except IntegrityError: pass

    # ---- write-back ----
    async def write(self, conv: dict, action: str, payload: dict, by: str = "agent"):
        """Record the intent first, then call the TMS with a key derived from it."""
        cid, who = conv["id"], (W.c.tenant == conv["tenant"], W.c.ndr_id == conv["ndr_id"], W.c.action == action)
        key = digest(conv["tenant"], conv["ndr_id"], action, repr(sorted(payload.items())))
        row = self.store.one(sa.select(W).where(*who))
        if row and row["status"] == "rejected":      # definitely not applied: a new attempt is safe
            self.store.run(W.delete().where(W.c.key == row["key"])); row = None
        if row and row["key"] != key:
            self.store.event(cid, "tms_blocked", action=action, why="a different one is already recorded for this NDR")
            raise TmsError("already written", 409)
        if row and row["status"] == "done": return
        if not row:
            try: self.store.run(W.insert().values(key=key, tenant=conv["tenant"], ndr_id=conv["ndr_id"], action=action,
                                                  conversation_id=cid, payload=payload, status="pending"))
            except IntegrityError: raise TmsError("concurrent write", 409)
        await self._send(conv, key, action, payload, by)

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
            async with self.locks[w["conversation_id"]]:
                now = self.store.one(sa.select(W).where(W.c.key == w["key"]))
                if not now or now["status"] != "pending": continue
                conv = self.store.get(w["conversation_id"])
                try: await self._send(conv, w["key"], w["action"], w["payload"], "retry")
                except TmsError: continue
                if conv["outcome"] == "handoff":
                    s = State(**conv["state"]); s.outcome = w["action"]; s.written.append(w["action"])
                    self._save(conv, s)      # needs_ops stays on: the customer was told a person would call

    # ---- ops ----
    async def takeover(self, cid: str, human: bool):
        async with self.locks[cid]:              # waits for a reply in progress
            self.store.update(cid, mode="human" if human else "bot")
            self.store.event(cid, "takeover" if human else "release")

    async def ops_message(self, cid: str, text: str):
        async with self.locks[cid]:
            conv = self.store.get(cid)
            if self.opted_out(conv["tenant"], conv["ndr"]): raise PermissionError("Customer opted out")
            if conv["mode"] != "human": raise PermissionError("Take over first")
            self.store.event(cid, "ops", text=text)
            self.store.update(cid)

    async def ops_action(self, cid: str, action: str, payload: dict):
        async with self.locks[cid]:
            conv = self.store.get(cid)
            if action == "reattempt":
                if payload.get("date") not in [d.isoformat() for d in agent.valid_days(datetime.now(IST))] or payload.get("slot") not in agent.SLOT_CUTOFF:
                    raise ValueError("Pick today to 3 days ahead, not a Sunday, and a slot")
            if action != "resolve": await self.write(conv, action, payload, by="ops")
            s = State(**conv["state"])
            s.stage, s.needs_ops = "closed", False
            if action != "resolve": s.outcome = action; s.written.append(action)
            self.store.event(cid, "ops_resolved", action=action)
            self._save(conv, s)

    # ---- background ----
    async def ingest(self, ndr: dict):
        tenant = digest(config.TMS_API_KEY)[:16]
        pilot = (C.c.channel == "pilot", C.c.tenant == tenant)
        if self.store.one(sa.select(C.c.id).where(*pilot, C.c.ndr_id == ndr["ndr_id"])): return
        if self.store.one(sa.select(sa.func.count().label("n")).where(*pilot))["n"] >= config.MAX_CONTACTS: return
        await self.start(ndr, config.TMS_API_KEY, "pilot")

    async def poll(self):
        async for ndr in TmsClient(config.TMS_API_KEY, self.http).open_ndrs(pause=4): await self.ingest(ndr)

    async def remind_due(self):
        due = ts() - config.REMINDER_MINUTES * 60
        for row in self.store.run(sa.select(C.c.id).where(C.c.stage != "closed", C.c.mode == "bot", C.c.updated_at < due)):
            async with self.locks[row["id"]]:
                conv = self.store.get(row["id"])
                if conv["stage"] == "closed" or conv["mode"] != "bot" or conv["updated_at"] >= due: continue
                if self.opted_out(conv["tenant"], conv["ndr"]): continue
                s = State(**conv["state"])
                text = agent.remind(s, conv["ndr"])
                if text: self.store.event(conv["id"], "agent", text=text, reminder=True)
                self._save(conv, s)

    # ---- metrics ----
    def metrics(self) -> dict:
        rows = self.store.run(sa.select(C.c.outcome, C.c.replied, C.c.needs_ops, C.c.created_at, C.c.resolved_at, C.c.reason, C.c.state)
                              .where(C.c.channel == "pilot"))
        rows = [r for r in rows if r["outcome"] != "opt_out" or r["replied"]]
        n, saved = len(rows), sum(r["outcome"] in RESCUED for r in rows)
        times = [r["resolved_at"] - r["created_at"] for r in rows if r["resolved_at"]]
        tin, tout = (sum(r["state"]["llm_tokens"][k] for r in rows) for k in (0, 1))
        cost = (tin * config.USD_IN + tout * config.USD_OUT) / 1e6 * config.USD_INR + n * config.MESSAGE_INR
        by = {}
        for r in rows:
            b = by.setdefault(r["reason"], [0, 0]); b[0] += 1; b[1] += r["outcome"] in RESCUED
        return {"contacted": n, "replied": sum(r["replied"] for r in rows), "resolved": len(times), "rescued": saved,
                "rescued_pct": round(100 * saved / n, 1) if n else None, "needs_ops": sum(r["needs_ops"] for r in rows),
                "median_minutes_to_resolve": round(median(times) / 60, 1) if times else None,
                "inr_per_rescue": round(cost / saved, 2) if saved else None, "by_reason": by}


class Port:
    """What the agent may ask of the TMS, bound to one conversation."""
    def __init__(self, service: Service, conv: dict): self.service, self.conv = service, conv
    async def pincode_ok(self, pincode: str) -> bool:
        ok = await self.service.tms(self.conv).pincode_ok(pincode)
        self.service.store.event(self.conv["id"], "pincode_check", pincode=pincode, serviceable=ok)
        return ok
    async def write(self, action: str, ndr: dict, payload: dict): await self.service.write(self.conv, action, payload)
