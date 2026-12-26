"""HTTP transport for the TMS: rate limit, retries, backoff, idempotency."""
import asyncio
import logging
import random
import time
from collections import deque

import httpx

from ..agent import TmsError

log = logging.getLogger("ndr.tms")


class RateLimiter:
    """Sliding window, one per TMS key. In-process, so run a single worker process."""
    def __init__(self, limit: int = 30, window: float = 60.0, clock=time.monotonic, sleep=asyncio.sleep):
        self.limit, self.window, self.clock, self.sleep = limit, window, clock, sleep
        self.sent: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self.lock:
            while True:
                now = self.clock()
                while self.sent and now - self.sent[0] >= self.window: self.sent.popleft()
                if len(self.sent) < self.limit:
                    self.sent.append(now)
                    return
                await self.sleep(self.window - (now - self.sent[0]) + 0.01)


class Transport:
    def __init__(self, client: httpx.AsyncClient, limiter: RateLimiter, attempts: int = 6, base: float = 0.4,
                 deadline: float = 25.0, sleep=asyncio.sleep, clock=time.monotonic):
        self.client, self.limiter, self.attempts, self.base = client, limiter, attempts, base
        self.deadline, self.sleep, self.clock = deadline, sleep, clock

    async def request(self, method: str, path: str, *, idempotency_key: str | None = None,
                      headers_extra: dict | None = None, **kw) -> httpx.Response:
        """Retries 429, 5xx and lost responses. A write must carry a key, and every
        retry reuses it, so a write that succeeded silently is not applied twice.
        Gives up after `deadline` seconds: a customer is waiting for the reply, and
        an unfinished write is retried later in the background with the same key."""
        if method != "GET" and not idempotency_key: raise ValueError("write without idempotency key")
        headers = dict(headers_extra or {})
        if idempotency_key: headers["Idempotency-Key"] = idempotency_key
        why, start = "", self.clock()
        for n in range(self.attempts):
            await self.limiter.acquire()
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
            log.warning("tms %s attempt %d failed: %s", method, n + 1, why)  # no path: it can hold ids
            if n + 1 == self.attempts or self.clock() - start + wait > self.deadline: break
            await self.sleep(wait)
        raise TmsError(why)
