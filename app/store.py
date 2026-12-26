"""Persistence. Events are append-only: they are both the chat and the audit timeline."""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa

from . import config

meta = sa.MetaData()
conversations = sa.Table("conversations", meta,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("channel", sa.String(8), index=True),      # pilot | eval (kept out of metrics)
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
    sa.Column("status", sa.String(10), index=True),      # pending | done | rejected
    sa.UniqueConstraint("tenant", "ndr_id", "action"))
optouts = sa.Table("optouts", meta, sa.Column("who", sa.String(64), primary_key=True), sa.Column("at", sa.Float))


def ts() -> float: return datetime.now(timezone.utc).timestamp()


class Store:
    def __init__(self, url: str = config.DATABASE_URL):
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
        if url in ("sqlite://", "sqlite:///:memory:"): kw["poolclass"] = sa.StaticPool
        self.db = sa.create_engine(url, **kw)
        meta.create_all(self.db)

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
