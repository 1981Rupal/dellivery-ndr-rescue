"""In-memory TMS following the published docs, with failure injection."""
import random
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def make(ndrs: list[dict], error_rate=0.0, lose_rate=0.0, seed=1):
    app, rnd = FastAPI(), random.Random(seed)
    app.applied, app.seen, app.chaos = [], {}, Counter()
    err = lambda code, why: JSONResponse({"error": {"code": why, "message": why}}, code)

    @app.middleware("http")
    async def flaky(req: Request, nxt):
        if rnd.random() < error_rate: app.chaos["500"] += 1; return err(500, "INTERNAL")
        r = await nxt(req)
        if req.method == "POST" and rnd.random() < lose_rate:      # applied, but the reply is lost
            app.chaos["lost"] += 1; return err(504, "TIMEOUT")
        return r

    @app.get("/v1/ndr")
    async def ndr(awb: str = "", page: int = 1, per_page: int = 50):
        rows = [n for n in ndrs if not awb or n["awb"] == awb]
        return {"data": rows[(page - 1) * per_page: page * per_page], "next_page": page + 1 if page * per_page < len(rows) else None}

    @app.get("/v1/pincodes/{pin}")
    async def pincode(pin: str): return {"pincode": pin, "serviceable": pin != "560999"}

    @app.post("/v1/shipments/{awb}/{what}")
    async def write(awb: str, what: str, req: Request):
        key = req.headers.get("idempotency-key")
        if not key or key not in app.seen:
            app.seen[key] = 1; app.applied.append((awb, what, await req.json()))
        return {"ok": True}
    return app
