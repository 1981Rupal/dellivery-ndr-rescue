"""HTTP transport for the TMS: rate limit, retries, backoff, idempotency."""
import asyncio
import logging
import math
import random
import time

import httpx
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from ..agent import TmsError
from ..store import Store, rates, ts

log = logging.getLogger("ndr.tms")


class RateLimiter:
    """Sliding window per TMS key, kept in the database so all copies of the app share it.
    A slot is claimed with compare-and-swap on `version`: if two copies race, one retries."""
    def __init__(self, store: Store, name: str, limit: int = 30, window: float = 60.0, clock=ts, sleep=asyncio.sleep):
        self.store, self.name, self.limit, self.window, self.clock, self.sleep = store, name, limit, window, clock, sleep

    async def acquire(self, patience: float = math.inf) -> float:
        """Wait for a place, and return the seconds waited. Raises if it would take longer than `patience`."""
        waited = 0.0
        while (wait := self._claim()) is not None:
            if waited + wait > patience: raise TmsError("TMS request limit reached")
            await self.sleep(wait); waited += wait
        return waited

    def pause(self, seconds: float) -> None:
        """The TMS says the minute is used up, perhaps by calls made outside this app with the same key.
        Fill the window, so every copy of the app waits until then."""
        now = self.clock()
        self.store.run(rates.update().where(rates.c.name == self.name)
                       .values(stamps=[now + seconds - self.window] * self.limit, version=rates.c.version + 1))

    def _claim(self) -> float | None:
        """None when a slot was claimed, otherwise the seconds to wait before trying again."""
        now = self.clock()
        row = self.store.one(sa.select(rates).where(rates.c.name == self.name))
        if not row:
            try: self.store.run(rates.insert().values(name=self.name, stamps=[now], version=1))
            except IntegrityError: return 0.01
            return None
        recent = [t for t in row["stamps"] if now - t < self.window]
        if len(recent) >= self.limit: return self.window - (now - recent[0]) + 0.01
        won = self.store.run(rates.update().where(rates.c.name == self.name, rates.c.version == row["version"])
                             .values(stamps=recent + [now], version=row["version"] + 1))
        return None if won else 0.01


class Transport:
    def __init__(self, client: httpx.AsyncClient, limiter: RateLimiter, attempts: int = 6, base: float = 0.4,
                 deadline: float = 25.0, queue: float = 90.0, sleep=asyncio.sleep, clock=time.monotonic):
        self.client, self.limiter, self.attempts, self.base = client, limiter, attempts, base
        self.deadline, self.queue, self.sleep, self.clock = deadline, queue, sleep, clock

    async def request(self, method: str, path: str, *, idempotency_key: str | None = None,
                      headers_extra: dict | None = None, **kw) -> httpx.Response:
        """Retries 429, 5xx and lost responses. A write must carry a key, and every
        retry reuses it, so a write that succeeded silently is not applied twice.
        Gives up after `deadline` seconds of trying, plus at most `queue` seconds waiting for
        the request limit, ours or a 429 from the TMS. It clears within 60 s. A customer is
        waiting, so an unfinished write is retried later in the background with the same key."""
        if method != "GET" and not idempotency_key: raise ValueError("write without idempotency key")
        headers = dict(headers_extra or {})
        if idempotency_key: headers["Idempotency-Key"] = idempotency_key
        why, start, queued, n = "", self.clock(), 0.0, 0
        while True:
            queued += await self.limiter.acquire(self.queue - queued)      # no status on the error: treated as "outcome unknown"
            wait = random.uniform(0.5, 1) * self.base * 2 ** n
            try:
                r = await self.client.request(method, path, headers=headers, **kw)
            except httpx.TransportError as e:
                why = type(e).__name__
            else:
                if r.status_code < 400: return r
                why = f"HTTP {r.status_code}"
                if r.status_code != 429 and r.status_code < 500:
                    raise TmsError(why, r.status_code)
                try: wait = max(wait, float(r.headers.get("Retry-After", 0)))
                except ValueError: pass
                if r.status_code == 429:               # not a failed attempt: wait for our turn, in acquire()
                    log.warning("tms %s: request limit, waiting %.0f s", method, wait)
                    self.limiter.pause(max(wait, 1))
                    continue
            n += 1
            log.warning("tms %s attempt %d failed: %s", method, n, why)  # no path: it can hold ids
            if n == self.attempts or self.clock() - start - queued + wait > self.deadline: break
            await self.sleep(wait)
        raise TmsError(why)
