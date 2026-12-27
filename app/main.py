import asyncio
import hashlib
import hmac
import logging
import os
import pathlib
import secrets
import time
from contextlib import asynccontextmanager
from typing import Literal

import httpx
import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config
from .agent import State, TmsError
from .service import RESCUED, TESTS, Service, Unsure
from .store import Store, brands as B, conversations as C, events as E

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
        jobs = [] if config.SERVERLESS else [every(60, svc.remind_due), every(60, svc.retry_pending)]
        if jobs and config.TMS_API_KEY: jobs.append(every(config.POLL_SECONDS, svc.poll))
        tasks = [asyncio.create_task(j) for j in jobs]
        yield
        for t in tasks: t.cancel()

app = FastAPI(title="NDR Rescue", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
def svc(request: Request) -> Service: return request.app.state.svc


@app.exception_handler(TimeoutError)
async def busy(request: Request, e: TimeoutError): return JSONResponse({"detail": "Busy, please try again"}, 503)


# ---- ops sign-in: a signed cookie for the browser, HTTP Basic for scripts ----
COOKIE, SESSION_HOURS = "ndr_ops", 12

def same(a: str, b: str) -> bool: return bool(b) and secrets.compare_digest(a.encode(), b.encode())

def sign(expires: str) -> str:
    # Keyed by the password, so changing the password signs everyone out.
    return hmac.new(config.OPS_PASSWORD.encode(), f"ops:{expires}".encode(), hashlib.sha256).hexdigest()

def signed_in(request: Request) -> bool:
    if config.OPEN_CONSOLE: return True
    expires, _, mac = request.cookies.get(COOKIE, "").partition(".")
    return bool(config.OPS_PASSWORD) and expires.isdigit() and int(expires) > time.time() and same(mac, sign(expires))

def ops(request: Request, cred: HTTPBasicCredentials | None = Depends(HTTPBasic(auto_error=False))):
    if not signed_in(request) and not (cred and same(cred.password, config.OPS_PASSWORD)):
        raise HTTPException(401, "Please sign in")


class Text(BaseModel): text: str = Field(min_length=1, max_length=2000)
class Call(BaseModel):                       # a new status, or a key and the question it answers
    status: Literal["answered", "declined", "missed", "ended", "dialled"] = "ended"
    key: str | None = Field(None, pattern=r"^\d$")
    step: int = 0
class OpsText(Text): sure: bool = False      # a second click, when the text sounds like a promise
class EvalStart(BaseModel): awb: str; tms_api_key: str = Field(pattern=r"^[!-~]+$")      # a key that fits in a header
class Login(BaseModel): password: str = Field(max_length=200)
class Sandbox(BaseModel):
    reason: Literal["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"]
    language: Literal["en", "hi", "ta"]
class Takeover(BaseModel): human: bool
class Brand(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    tone: Literal["neutral", "warm"]
    allowed_actions: list[Literal["reattempt", "address_update", "prepaid", "rto"]] = Field(min_length=1)
    languages: list[Literal["en", "hinglish", "hi", "ta"]] = Field(min_length=1)
    support: str = Field("", max_length=60, pattern=r"^[\w\s+().,@:-]*$")   # customers will read this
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
    try: ndr = await s.client(b.tms_api_key).ndr(b.awb)
    except TmsError as e: raise HTTPException(502, f"TMS: {e}")
    if not ndr: raise HTTPException(404, "No NDR for this AWB")
    cid, texts = await s.start(ndr, b.tms_api_key, "eval")
    return {"conversation_id": cid, "messages": [{"text": t} for t in texts]}

@app.post("/api/eval/conversations/{cid}/messages", dependencies=[Depends(hooks)])
async def eval_message(cid: str, b: Text, s: Service = Depends(svc)):
    if found(s, cid)["channel"] not in TESTS: raise HTTPException(404)
    return {"messages": [{"text": t} for t in await s.receive(cid, b.text)]}


# ---- customer chat: the link itself is the credential ----
QUICK = {"en": ["Yes", "No"], "hinglish": ["Haan", "Nahi"], "hi": ["हाँ", "नहीं"], "ta": ["ஆம்", "இல்லை"]}

@app.get("/c/{cid}")
async def chat_page(cid: str, s: Service = Depends(svc)): found(s, cid); return FileResponse(STATIC / "chat.html")

@app.get("/api/chat/{cid}")
async def chat_read(cid: str, after: int = 0, s: Service = Depends(svc)):
    conv = found(s, cid)
    waiting = conv["stage"] == "confirm" and conv["mode"] == "bot"
    rows = [{"id": e["id"], "at": e["at"], "from": "me" if e["kind"] == "customer" else "them", "text": e["data"]["text"]}
            for e in s.store.timeline(cid, after) if e["kind"] in ("customer", "agent", "ops")]
    return {"brand": conv["brand"], "language": conv["language"], "messages": rows, "quick": QUICK[conv["language"]] if waiting else [], "call": s.call_view(conv), "can_call": s.can_call(conv)}

@app.post("/api/chat/{cid}")
async def chat_send(cid: str, b: Text, s: Service = Depends(svc)):
    found(s, cid); await s.receive(cid, b.text); return {"ok": True}

@app.post("/api/chat/{cid}/call")
async def chat_call(cid: str, b: Call, s: Service = Depends(svc)):
    found(s, cid)
    await (s.press(cid, b.key, b.step) if b.key else s.call_status(cid, b.status))
    return s.call_view(found(s, cid)) or {"status": "ended"}


# ---- TMS webhook: only a hint, so the event is re-read from the TMS ----
@app.post("/api/tms/webhook/{token}")
async def webhook(token: str, request: Request, s: Service = Depends(svc)):
    if not config.WEBHOOK_TOKEN or not secrets.compare_digest(token.encode(), config.WEBHOOK_TOKEN.encode()): raise HTTPException(404)
    body = await request.json()
    awb = body.get("awb") or next((v["awb"] for v in body.values() if isinstance(v, dict) and "awb" in v), None)
    if awb:
        ndr = await s.client(config.TMS_API_KEY).ndr(str(awb))
        if ndr: await s.ingest(ndr)
    return {"ok": True}


# ---- scheduled jobs on Vercel (see vercel.json); each one is safe to run twice ----
@app.get("/api/cron/tick")
async def tick(request: Request, s: Service = Depends(svc)):
    if not same(request.headers.get("authorization", ""), config.CRON_SECRET and f"Bearer {config.CRON_SECRET}"):
        raise HTTPException(401)
    done = {}
    for job in (s.retry_pending, s.remind_due, *([s.poll] if config.TMS_API_KEY else [])):
        try: await job(); done[job.__name__] = "ok"
        except Exception as e:
            done[job.__name__] = type(e).__name__
            log.error("%s failed: %s", job.__name__, type(e).__name__)
    return done


# ---- ops console ----
@app.get("/login")
async def login_page(): return RedirectResponse("/ops") if config.OPEN_CONSOLE else FileResponse(STATIC / "login.html")

@app.post("/api/login")
async def login(b: Login, request: Request):
    if not same(b.password, config.OPS_PASSWORD): raise HTTPException(401, "That password is not right")
    expires = str(int(time.time() + SESSION_HOURS * 3600))
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, f"{expires}.{sign(expires)}", max_age=SESSION_HOURS * 3600, httponly=True, samesite="lax",
                 secure=config.SERVERLESS)
    return r

@app.post("/api/logout")
async def logout():
    r = JSONResponse({"ok": True}); r.delete_cookie(COOKIE); return r

@app.get("/")
async def home(): return RedirectResponse("/ops")
@app.get("/healthz")
async def health(s: Service = Depends(svc)): s.store.run(sa.text("select 1")); return {"ok": True}
@app.get("/ops")
async def console(request: Request):
    if not signed_in(request): return RedirectResponse("/login")
    page = (STATIC / "ops.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace('id="logout"', 'id="logout" hidden') if config.OPEN_CONSOLE else page)
@app.get("/api/ops/metrics", dependencies=[Depends(ops)])
async def metrics(s: Service = Depends(svc)): return s.metrics()

@app.get("/api/ops/conversations", dependencies=[Depends(ops)])
async def listing(s: Service = Depends(svc), channel: str = "pilot", status: str = "", reason: str = "",
                  brand: str = "", language: str = "", q: str = "", offset: int = 0):
    cond = [C.c.channel.in_(TESTS) if channel == "eval" else C.c.channel == channel]
    if status == "needs_ops": cond.append(C.c.needs_ops)
    elif status == "human": cond.append(C.c.mode == "human")
    elif status == "open": cond.append(C.c.stage != "closed")
    elif status == "rescued": cond.append(C.c.outcome.in_(RESCUED))
    elif status: cond.append(C.c.outcome == status)
    for col, v in ((C.c.reason, reason), (C.c.brand, brand), (C.c.language, language)):
        if v: cond.append(col == v)
    if q: cond.append(C.c.awb.contains(q.strip(), autoescape=True))
    cols = [C.c[k] for k in ("id", "awb", "brand", "reason", "stage", "outcome", "language", "needs_ops", "mode", "replied", "updated_at", "ndr")]
    total = s.store.one(sa.select(sa.func.count().label("n")).where(*cond))["n"]
    items = s.store.run(sa.select(*cols).where(*cond).order_by(C.c.updated_at.desc(), C.c.id).limit(50).offset(offset))
    newest = sa.select(sa.func.max(E.c.id)).where(E.c.conversation_id.in_([c["id"] for c in items]),
                                                  E.c.kind.in_(["customer", "agent", "ops"])).group_by(E.c.conversation_id)
    last = {e["conversation_id"]: e for e in s.store.run(sa.select(E).where(E.c.id.in_(newest)))}
    for c in items:
        c["name"], e = c.pop("ndr")["customer"]["name"], last.get(c["id"])
        c["last"] = {"from": e["kind"], "text": e["data"]["text"][:120]} if e else None
    return {"total": total, "items": items}

@app.post("/api/ops/sandbox", dependencies=[Depends(ops)])
async def sandbox(b: Sandbox, s: Service = Depends(svc)):
    """Create a fresh failed delivery in the TMS sandbox and start its chat, for demos."""
    if not config.TMS_API_KEY: raise HTTPException(409, "Set TMS_API_KEY first")
    try: ndr = await s.client(config.TMS_API_KEY).create_test_ndr(b.reason, b.language)
    except TmsError as e: raise HTTPException(502, f"TMS: {e}")
    if not ndr: raise HTTPException(502, "The TMS did not return the new shipment")
    cid, _ = await s.start(ndr, config.TMS_API_KEY, "demo")
    return {"id": cid}

@app.get("/api/ops/conversations/{cid}", dependencies=[Depends(ops)])
async def detail(cid: str, s: Service = Depends(svc)):
    c = found(s, cid); c.pop("tms_api_key"); state = c.pop("state")
    return c | {"reminded": state["reminded"], "called": state.get("calls", 0) > 0, "call_blocked": s.call_blocked(c, State(**state))} | {"events": s.store.timeline(cid)}

@app.post("/api/ops/conversations/{cid}/takeover", dependencies=[Depends(ops)])
async def takeover(cid: str, b: Takeover, s: Service = Depends(svc)): found(s, cid); await s.takeover(cid, b.human); return {"ok": True}

@app.post("/api/ops/conversations/{cid}/remind", dependencies=[Depends(ops)])
async def remind(cid: str, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.remind_now(cid)
    except PermissionError as e: raise HTTPException(409, str(e))
    return {"ok": True}

@app.post("/api/ops/conversations/{cid}/call", dependencies=[Depends(ops)])
async def call(cid: str, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.call_now(cid)
    except PermissionError as e: raise HTTPException(409, str(e))
    return {"ok": True}

@app.post("/api/ops/sync", dependencies=[Depends(ops)])
async def sync(s: Service = Depends(svc)):
    if not config.TMS_API_KEY: raise HTTPException(409, "Set TMS_API_KEY first")
    try: return await s.sync()
    except TmsError as e: raise HTTPException(502, f"TMS: {e}")

@app.get("/api/ops/brands", dependencies=[Depends(ops)])
async def brand_list(s: Service = Depends(svc)):
    seen = {r["brand"] for r in s.store.run(sa.select(C.c.brand).distinct())}
    saved = {r["name"] for r in s.store.run(sa.select(B.c.name))}
    return [{"name": n} | s.brand(n) for n in sorted(seen | saved | set(config.BRANDS), key=str.lower)]

@app.post("/api/ops/brands", dependencies=[Depends(ops)])
async def brand_save(b: Brand, s: Service = Depends(svc)):
    s.save_brand(b.name, b.model_dump(exclude={"name"}) | {"support": b.support.strip()})
    return {"ok": True}

# ---- the eval harness, run live: the samples, or a file the visitor brings ----
@app.get("/api/ops/evals", dependencies=[Depends(ops)])
async def evals_samples():
    from evals import run as evals
    return await evals.report(evals.DATA.read_text(encoding="utf-8"))

@app.post("/api/ops/evals", dependencies=[Depends(ops)])
async def evals_upload(request: Request):
    from evals import run as evals
    if int(request.headers.get("content-length") or 0) > 2_000_000: raise HTTPException(413, "That file is over 2 MB")
    try: return await evals.report((await request.body()).decode("utf-8-sig"))
    except UnicodeDecodeError: raise HTTPException(422, "Save the file as UTF-8 text")
    except ValueError as e: raise HTTPException(422, str(e))

@app.post("/api/ops/conversations/{cid}/messages", dependencies=[Depends(ops)])
async def ops_message(cid: str, b: OpsText, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.ops_message(cid, b.text, b.sure)
    except Unsure as e: raise HTTPException(428, str(e))
    except PermissionError as e: raise HTTPException(409, str(e))
    return {"ok": True}

@app.post("/api/ops/conversations/{cid}/action", dependencies=[Depends(ops)])
async def ops_action(cid: str, b: Action, s: Service = Depends(svc)):
    found(s, cid)
    try: await s.ops_action(cid, b.action, {"date": b.date, "slot": b.slot} if b.action == "reattempt" else {})
    except ValueError as e: raise HTTPException(422, str(e))
    except TmsError as e: raise HTTPException(502, f"TMS did not accept it: {e}")
    return {"ok": True}

app.mount("/static", StaticFiles(directory=STATIC), name="static")
