"""Persistence. Events are append-only: they are both the chat and the audit timeline."""
import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, IntegrityError

from . import config

meta = sa.MetaData()
conversations = sa.Table("conversations", meta,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("channel", sa.String(8), index=True),      # pilot | eval (test hooks) | demo (console). Only pilot counts in metrics
    sa.Column("tenant", sa.String(16), index=True),      # hash of the TMS key
    sa.Column("tms_api_key", sa.String(200)),            # only set for eval conversations
    sa.Column("awb", sa.String(64), index=True), sa.Column("ndr_id", sa.String(64), index=True),
    sa.Column("brand", sa.String(64)), sa.Column("reason", sa.String(40)),
    sa.Column("ndr", sa.JSON), sa.Column("state", sa.JSON),
    sa.Column("stage", sa.String(10), index=True), sa.Column("outcome", sa.String(20), index=True),
    sa.Column("language", sa.String(10)), sa.Column("needs_ops", sa.Boolean),
    sa.Column("mode", sa.String(6)),                     # bot | human
    sa.Column("replied", sa.Boolean, default=False),
    sa.Column("created_at", sa.Float), sa.Column("updated_at", sa.Float), sa.Column("resolved_at", sa.Float))
events = sa.Table("events", meta,
    sa.Column("id", sa.Integer, primary_key=True), sa.Column("conversation_id", sa.String(32), index=True),
    sa.Column("at", sa.Float), sa.Column("kind", sa.String(20)), sa.Column("data", sa.JSON))
# One row per (tenant, NDR, action): the database itself forbids a second reschedule.
writes = sa.Table("writes", meta,
    sa.Column("key", sa.String(64), primary_key=True), sa.Column("tenant", sa.String(16)),
    sa.Column("ndr_id", sa.String(64)), sa.Column("action", sa.String(20)),
    sa.Column("conversation_id", sa.String(32)), sa.Column("payload", sa.JSON),
    sa.Column("status", sa.String(10), index=True),      # pending | done | rejected | superseded
    sa.UniqueConstraint("tenant", "ndr_id", "action"))
optouts = sa.Table("optouts", meta, sa.Column("who", sa.String(64), primary_key=True), sa.Column("at", sa.Float))

brands = sa.Table("brands", meta, sa.Column("name", sa.String(64), primary_key=True), sa.Column("settings", sa.JSON))

# Shared by every running copy of the app (Vercel starts several), so not kept in memory.
locks = sa.Table("locks", meta, sa.Column("name", sa.String(120), primary_key=True),
    sa.Column("owner", sa.String(32)), sa.Column("until", sa.Float))
rates = sa.Table("rates", meta, sa.Column("name", sa.String(64), primary_key=True),
    sa.Column("stamps", sa.JSON), sa.Column("version", sa.Integer))


def ts() -> float: return datetime.now(timezone.utc).timestamp()


class Store:
    def __init__(self, url: str = config.DATABASE_URL):
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {
            "pool_pre_ping": True, "pool_size": 3, "max_overflow": 4, "pool_recycle": 240,
            "connect_args": {"prepare_threshold": None}}   # Neon's pooler does not keep prepared statements
        if url in ("sqlite://", "sqlite:///:memory:"): kw["poolclass"] = sa.StaticPool
        self.db = sa.create_engine(url, **kw)
        try: meta.create_all(self.db)
        except DBAPIError: meta.create_all(self.db)   # another copy was creating them at the same moment

    def run(self, q):
        with self.db.begin() as c:
            r = c.execute(q)
            return [dict(x) for x in r.mappings()] if r.returns_rows else r.rowcount

    def one(self, q): return next(iter(self.run(q)), None)

    def create(self, **v) -> str:
        cid = uuid.uuid4().hex   # unguessable: it is also the customer's chat link
        self.run(conversations.insert().values(id=cid, mode="bot", replied=False, created_at=ts(), updated_at=ts(), **v))
        return cid

    def get(self, cid: str): return self.one(sa.select(conversations).where(conversations.c.id == cid))

    def update(self, cid: str, **v):
        self.run(conversations.update().where(conversations.c.id == cid).values(updated_at=ts(), **v))

    def event(self, cid: str, kind: str, **data):
        self.run(events.insert().values(conversation_id=cid, at=ts(), kind=kind, data=data))

    def timeline(self, cid: str, after: int = 0):
        return self.run(sa.select(events).where(events.c.conversation_id == cid, events.c.id > after).order_by(events.c.id))

    def last_event(self, cid: str) -> int:
        return self.one(sa.select(sa.func.max(events.c.id).label("n")).where(events.c.conversation_id == cid))["n"]

    # ---- coordination between copies of the app ----
    @asynccontextmanager
    async def lock(self, name: str, lease: float = 270, wait: float = 100):
        """One holder at a time. The lease frees it if the holder crashes. It outlasts the two
        TMS calls one message can need, at up to 125 seconds each (see tms/transport.py)."""
        owner, give_up = uuid.uuid4().hex, ts() + wait
        while not self._take(name, owner, lease):
            if ts() > give_up: raise TimeoutError(f"busy: {name.split(':')[0]}")
            await asyncio.sleep(0.15)
        try: yield
        finally: self.run(locks.delete().where(locks.c.name == name, locks.c.owner == owner))

    def _take(self, name: str, owner: str, lease: float) -> bool:
        now = ts()
        row = self.one(sa.select(locks).where(locks.c.name == name))
        if row and row["until"] > now: return False
        if row:   # expired: only one of the waiting copies can match the old owner
            return self.run(locks.update().where(locks.c.name == name, locks.c.owner == row["owner"])
                            .values(owner=owner, until=now + lease)) == 1
        try: self.run(locks.insert().values(name=name, owner=owner, until=now + lease))
        except IntegrityError: return False
        return True
