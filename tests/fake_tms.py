"""In-memory TMS that behaves like the real sandbox (probed 26 Dec 2026), with failure injection.

Like the real one: a repeated Idempotency-Key replays the first answer, even with a
different body; a new key is applied again (a second REATTEMPT_SCHEDULED); conflicting
writes are accepted (a re-attempt after an RTO); unserviceable pincodes give 422.
"""
import random
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

UNSERVICEABLE = {"560999", "999999"}


def make(ndrs: list[dict], error_rate=0.0, lose_rate=0.0, seed=1):
    app, rnd = FastAPI(), random.Random(seed)
    app.applied, app.seen, app.chaos = [], {}, Counter()
    ships = {n["awb"]: {"awb": n["awb"], "status": "NDR", "payment_mode": "COD", "address": dict(n["address"]),
                        "next_attempt": None, "opted_out": False, "payment_link": None,
                        "timeline": [{"event": "DELIVERY_FAILED", "detail": n["reason_code"]}]} for n in ndrs}
    app.ships = ships
    err = lambda code, why: JSONResponse({"error": {"code": why, "message": why}}, code)

    @app.middleware("http")
    async def flaky(req: Request, nxt):
        if rnd.random() < error_rate: app.chaos["500"] += 1; return err(500, "INTERNAL")
        r = await nxt(req)
        if req.method == "POST" and r.status_code < 300 and rnd.random() < lose_rate:   # applied, reply lost
            app.chaos["lost"] += 1; return err(504, "TIMEOUT")
        return r

    @app.get("/v1/ndr")
    async def ndr(awb: str = "", page: int = 1, per_page: int = 50):
        rows = [n for n in ndrs if not awb or n["awb"] == awb]
        return {"data": rows[(page - 1) * per_page: page * per_page], "page": page, "per_page": per_page,
                "total": len(rows), "next_page": page + 1 if page * per_page < len(rows) else None}

    @app.get("/v1/shipments/{awb}")
    async def shipment(awb: str):
        return ships[awb] if awb in ships else err(404, "NOT_FOUND")

    @app.get("/v1/pincodes/{pin}")
    async def pincode(pin: str):
        valid = len(pin) == 6 and pin.isdigit()
        return {"pincode": pin, "valid": valid, "serviceable": valid and pin not in UNSERVICEABLE}

    @app.post("/v1/shipments/{awb}/{what}")
    async def write(awb: str, what: str, req: Request):
        key, body = req.headers.get("idempotency-key"), await req.json()
        if key and key in app.seen: return app.seen[key]          # replay, whatever the body
        s = ships.get(awb)
        if s is None: return err(404, "NOT_FOUND")
        if what == "address" and body.get("pincode") in UNSERVICEABLE: return err(422, "NOT_SERVICEABLE")
        if what == "reattempt" and body.get("slot") not in ("morning", "afternoon", "evening"): return err(422, "BAD_SLOT")
        event = {"reattempt": "REATTEMPT_SCHEDULED", "address": "ADDRESS_UPDATED", "payment-mode": "PAYMENT_LINK_SENT",
                 "rto": "RTO_CONFIRMED", "opt-out": "CUSTOMER_OPTED_OUT"}[what]
        if what == "reattempt": s["status"], s["next_attempt"] = event, {"date": body["date"], "slot": body["slot"]}
        if what == "rto": s["status"] = event
        if what == "address": s["address"] = {**s["address"], **body}
        if what == "payment-mode": s["payment_mode"], s["payment_link"] = "PREPAID_PENDING", f"https://pay.example/{awb}"
        if what == "opt-out": s["opted_out"] = True
        s["timeline"].append({"event": event, "detail": str(body)})
        app.applied.append((awb, what, body))
        answer = {k: v for k, v in s.items() if k != "timeline"}
        if key: app.seen[key] = answer
        return answer
    return app
