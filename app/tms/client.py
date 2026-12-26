"""Typed calls to the Dellivery TMS. The only module that knows its paths."""
import asyncio
import hashlib
import uuid

import httpx

from .. import config
from ..agent import TmsError
from ..store import Store
from .transport import RateLimiter, Transport


class TmsClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient, store: Store):
        limiter = RateLimiter(store, hashlib.sha256(api_key.encode()).hexdigest())   # the limit is per key
        self.t = Transport(http, limiter, base=config.TMS_BACKOFF)
        self.auth = {"Authorization": f"Bearer {api_key}"}

    async def _get(self, path: str, **params) -> dict:
        return (await self.t.request("GET", path, params=params, headers_extra=self.auth)).json()

    @staticmethod
    def _items(body) -> list[dict]:
        if isinstance(body, list): return body
        if "awb" in body: return [body]
        return next((v for v in body.values() if isinstance(v, list)), [])

    async def ndr(self, awb: str) -> dict | None:
        items = self._items(await self._get("/v1/ndr", awb=awb))
        return next((n for n in items if n.get("awb") == awb), None)

    async def shipment(self, awb: str) -> dict:
        """Status, next_attempt, opted_out and the TMS's own timeline."""
        return await self._get(f"/v1/shipments/{awb}")

    async def create_test_ndr(self, reason: str, language: str) -> dict | None:
        """Sandbox only: a fresh failed delivery to demo with."""
        r = await self.t.request("POST", "/v1/sandbox/ndr", idempotency_key=uuid.uuid4().hex, headers_extra=self.auth,
                                 json={"reason_code": reason, "language": language, "customer_name": "Asha Verma"})
        body = r.json()
        return await self.ndr((body.get("ndr") or body)["awb"])

    async def open_ndrs(self, pause: float = 0):
        page = 1
        while page:
            body = await self._get("/v1/ndr", status="open", page=page, per_page=50)
            for n in self._items(body): yield n
            page = body.get("next_page")
            if page: await asyncio.sleep(pause)   # leave most of the quota for live chats

    async def pincode_ok(self, pincode: str) -> bool:
        try: body = await self._get(f"/v1/pincodes/{pincode}")
        except TmsError as e:
            if e.status in (400, 404, 422): return False
            raise
        flags = [v for k, v in body.items() if "servic" in k.lower() and isinstance(v, bool)]
        if not flags: raise TmsError("unexpected pincode response")   # do not guess: a person checks
        return flags[0]

    async def write(self, action: str, ndr: dict, payload: dict, key: str) -> None:
        path, body = {
            "reattempt": ("reattempt", payload),
            "address_update": ("address", {"line1": payload.get("line1"), "landmark": payload.get("landmark") or "",
                                           "city": ndr["address"]["city"], "pincode": payload.get("pincode")}),
            "prepaid": ("payment-mode", {"mode": "prepaid"}),
            "rto": ("rto", {"reason": payload.get("reason", "Customer confirmed return on chat")}),
            "opt_out": ("opt-out", {}),
        }[action]
        await self.t.request("POST", f"/v1/shipments/{ndr['awb']}/{path}", json=body,
                             idempotency_key=key, headers_extra=self.auth)
