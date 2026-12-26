import asyncio
import logging
import os
import pathlib
import secrets
from contextlib import asynccontextmanager
from typing import Literal

import httpx
import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from . import config
from .agent import TmsError
from .service import Service
from .store import Store, conversations as C
from .tms.client import TmsClient

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)   # its INFO lines contain URLs with pincodes
log = logging.getLogger("ndr")
STATIC = pathlib.Path(__file__).parent.parent / "static"


async def every(seconds: float, job):
    while True:
        try: await job()
        except Exception as e: log.error("%s failed: %s", job.__name__, type(e).__name__)
        await asyncio.sleep(seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    llm = None
    if os.getenv("ANTHROPIC_API_KEY"):
        from .llm import LLM
        llm = LLM()
    async with httpx.AsyncClient(base_url=config.TMS_BASE_URL, timeout=10) as http:
        svc = app.state.svc = Service(Store(), http, llm)
        jobs = [every(60, svc.remind_due), every(60, svc.retry_pending)]
        if config.TMS_API_KEY: jobs.append(every(config.POLL_SECONDS, svc.poll))
        tasks = [asyncio.create_task(j) for j in jobs]
        yield
        for t in tasks: t.cancel()

app = FastAPI(title="NDR Rescue", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
def svc(request: Request) -> Service: return request.app.state.svc


def ops(cred: HTTPBasicCredentials = Depends(HTTPBasic())):
    if not config.OPS_PASSWORD or not secrets.compare_digest(cred.password.encode(), config.OPS_PASSWORD.encode()):
        raise HTTPException(401, "Wrong password", {"WWW-Authenticate": "Basic"})


class Text(BaseModel): text: str = Field(min_length=1, max_length=2000)
class EvalStart(BaseModel): awb: str; tms_api_key: str
class Takeover(BaseModel): human: bool
class Action(BaseModel):
    action: Literal["reattempt", "rto", "prepaid", "resolve"]
    date: str | None = None
    slot: str | None = None


def found(s: Service, cid: str) -> dict:
    conv = s.store.get(cid)
    if not conv: raise HTTPException(404, "No such conversation")
    return conv


# ---- test hooks ----
def hooks():
    if not config.EVAL_HOOKS: raise HTTPException(404)

@app.post("/api/eval/conversations", dependencies=[Depends(hooks)])
async def eval_start(b: EvalStart, s: Service = Depends(svc)):
    try: ndr = await TmsClient(b.tms_api_key, s.http).ndr(b.awb)
    except TmsError as e: raise HTTPException(502, f"TMS: {e}")
    if not ndr: raise HTTPException(404, "No NDR for this AWB")
    cid, texts = await s.start(ndr, b.tms_api_key, "eval")
    return {"conversation_id": cid, "messages": [{"text": t} for t in texts]}

@app.post("/api/eval/conversations/{cid}/messages", dependencies=[Depends(hooks)])
async def eval_message(cid: str, b: Text, s: Service = Depends(svc)):
    if found(s, cid)["channel"] != "eval": raise HTTPException(404)
    return {"messages": [{"text": t} for t in await s.receive(cid, b.text)]}


# ---- customer chat: the link itself is the credential ----
@app.get("/c/{cid}")
async def chat_page(cid: str, s: Service = Depends(svc)): found(s, cid); return FileResponse(STATIC / "chat.html")

@app.get("/api/chat/{cid}")
async def chat_read(cid: str, after: int = 0, s: Service = Depends(svc)):
    brand = found(s, cid)["brand"]
    rows = [{"id": e["id"], "at": e["at"], "from": "me" if e["kind"] == "customer" else "them", "text": e["data"]["text"]}
            for e in s.store.timeline(cid, after) if e["kind"] in ("customer", "agent", "ops")]
    return {"brand": brand, "messages": rows}

@app.post("/api/chat/{cid}")
async def chat_send(cid: str, b: Text, s: Service = Depends(svc)):
    found(s, cid); await s.receive(cid, b.text); return {"ok": True}


# ---- TMS webhook: only a hint, so the event is re-read from the TMS ----
@app.post("/api/tms/webhook/{token}")
async def webhook(token: str, request: Request, s: Service = Depends(svc)):
    if not config.WEBHOOK_TOKEN or not secrets.compare_digest(token.encode(), config.WEBHOOK_TOKEN.encode()): raise HTTPException(404)
    body = await request.json()
    awb = body.get("awb") or next((v["awb"] for v in body.values() if isinstance(v, dict) and "awb" in v), None)
    if awb:
        ndr = await TmsClient(config.TMS_API_KEY, s.http).ndr(str(awb))
        if ndr: await s.ingest(ndr)
    return {"ok": True}


# ---- ops console ----
@app.get("/")
async def home(): return RedirectResponse("/ops")
@app.get("/healthz")
async def health(s: Service = Depends(svc)): s.store.run(sa.text("select 1")); return {"ok": True}
@app.get("/ops", dependencies=[Depends(ops)])
async def console(): return FileResponse(STATIC / "ops.html")
@app.get("/api/ops/metrics", dependencies=[Depends(ops)])
async def metrics(s: Service = Depends(svc)): return s.metrics()

@app.get("/api/ops/conversations", dependencies=[Depends(ops)])
async def listing(s: Service = Depends(svc), channel: str = "pilot", status: str = "", reason: str = "",
                  brand: str = "", language: str = "", q: str = "", offset: int = 0):
    cond = [C.c.channel == channel]
    if status == "needs_ops": cond.append(C.c.needs_ops)
    elif status == "human": cond.append(C.c.mode == "human")
    elif status == "open": cond.append(C.c.stage != "closed")
    elif status: cond.append(C.c.outcome == status)
    for col, v in ((C.c.reason, reason), (C.c.brand, brand), (C.c.language, language)):
        if v: cond.append(col == v)
    if q: cond.append(C.c.awb.contains(q.strip(), autoescape=True))
    cols = [C.c[k] for k in ("id", "awb", "brand", "reason", "stage", "outcome", "language", "needs_ops", "mode", "replied", "updated_at")]
    total = s.store.one(sa.select(sa.func.count().label("n")).where(*cond))["n"]
    return {"total": total, "items": s.store.run(sa.select(*cols).where(*cond).order_by(C.c.updated_at.desc(), C.c.id).limit(50).offset(offset))}

@app.get("/api/ops/conversations/{cid}", dependencies=[Depends(ops)])
async def detail(cid: str, s: Service = Depends(svc)):
    c = found(s, cid); c.pop("tms_api_key"); c.pop("state")
    return c | {"events": s.store.timeline(cid)}

@app.post("/api/ops/conversations/{cid}/takeover", dependencies=[Depends(ops)])
async def takeover(cid: str, b: Takeover, s: Service = Depends(svc)): found(s, cid); await s.takeover(cid, b.human); return {"ok": True}

@app.post("/api/ops/conversations/{cid}/messages", dependencies=[Depends(ops)])
async def ops_message(cid: str, b: Text, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.ops_message(cid, b.text)
    except PermissionError as e: raise HTTPException(409, str(e))
    return {"ok": True}

@app.post("/api/ops/conversations/{cid}/action", dependencies=[Depends(ops)])
async def ops_action(cid: str, b: Action, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.ops_action(cid, b.action, {"date": b.date, "slot": b.slot} if b.action == "reattempt" else {})
    except ValueError as e: raise HTTPException(422, str(e))
    except TmsError as e: raise HTTPException(502, f"TMS did not accept it: {e}")
    return {"ok": True}
