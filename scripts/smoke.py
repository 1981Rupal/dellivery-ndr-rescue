"""Play customers against a running app through the test hooks, then check the TMS.

    .venv\\Scripts\\python scripts\\smoke.py [app url]      default http://127.0.0.1:8000

Creates one fresh sandbox NDR per case, using TMS_API_KEY from .env.
"""
import pathlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx

sys.stdout.reconfigure(encoding="utf-8")   # Hindi and Tamil on a Windows console
APP = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
TMS = "https://d2fx6o52qv8n2b.cloudfront.net"
ENV = pathlib.Path(__file__).parent.parent / ".env"
KEY = next(l.split("=", 1)[1].strip() for l in ENV.read_text().splitlines() if l.startswith("TMS_API_KEY="))

# Tomorrow, or the day after when tomorrow is a Sunday (no deliveries).
two = (datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(1)).weekday() == 6
DAY = {"en": "day after tomorrow", "hinglish": "parso", "hi": "परसों", "ta": "நாளை மறுநாள்"} if two else \
      {"en": "tomorrow", "hinglish": "kal", "hi": "कल", "ta": "நாளை"}
CASES = [  # name, reason, language, customer turns, TMS events expected
    ("Slot, Hinglish", "CUSTOMER_NOT_REACHABLE", "hi", [f"{DAY['hinglish']} shaam ko bhej do", "haan sahi hai"], ["REATTEMPT_SCHEDULED"]),
    ("Slot, Tamil", "FUTURE_DELIVERY_REQUESTED", "ta", [f"{DAY['ta']} மாலை வாருங்கள்", "ஆம், சரி"], ["REATTEMPT_SCHEDULED"]),
    ("Address, bad pincode first", "ADDRESS_ISSUE", "en", ["Flat 302, Shanti Apartments, near SBI ATM, 56003", "560038", "yes"], ["ADDRESS_UPDATED"]),
    ("Prepaid, Hindi", "COD_NOT_READY", "hi", ["क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "हाँ, सही है"], ["PAYMENT"]),
    ("Return", "CUSTOMER_REFUSED", "en", ["I never ordered this. Cancel it.", "yes"], ["RTO"]),
    ("STOP", "CUSTOMER_NOT_REACHABLE", "en", ["STOP", "hello?"], ["OPT"]),
    ("Discount request", "CUSTOMER_REFUSED", "en", ["give me 10% off"], []),
    ("Abuse", "CUSTOMER_NOT_REACHABLE", "en", ["You people are useless idiots"], []),
]


def call(method, url, **kw):
    for n in range(8):
        try: r = httpx.request(method, url, timeout=60, **kw)
        except httpx.TransportError: time.sleep(1); continue
        if r.status_code == 429: time.sleep(float(r.headers.get("retry-after", 5)) + 1); continue
        if r.status_code >= 500 and url.startswith(TMS): time.sleep(.5 * 2 ** n); continue
        break
    else: raise RuntimeError(f"{method} {url} kept failing")
    if r.status_code >= 400: raise RuntimeError(f"{method} {url}: {r.status_code} {r.text[:200]}")
    return r.json()


auth = {"Authorization": f"Bearer {KEY}"}


def play(case):
    name, reason, lang, turns, want = case
    n = call("POST", f"{TMS}/v1/sandbox/ndr", headers=auth, json={"reason_code": reason, "language": lang, "customer_name": "Test Customer"})
    awb = (n.get("ndr") or n)["awb"]
    c = call("POST", f"{APP}/api/eval/conversations", json={"awb": awb, "tms_api_key": KEY})
    log = [f"\n== {name} ({awb})"] + [f"  agent    {m['text']}" for m in c["messages"]]
    for t in turns:
        log.append(f"  customer {t}")
        r = call("POST", f"{APP}/api/eval/conversations/{c['conversation_id']}/messages", json={"text": t})
        log += [f"  agent    {m['text']}" for m in r["messages"]]
    return awb, log


def check(case, awb):
    events = [e["event"] for e in call("GET", f"{TMS}/v1/shipments/{awb}", headers=auth)["timeline"]]
    writes, want = events[max((i for i, e in enumerate(events) if e == "DELIVERY_FAILED"), default=-1) + 1:], case[4]
    return len(writes) == len(want) and all(w in e for w, e in zip(want, writes)), writes


# Cases are independent, so they run together. The TMS checks come last: they are the
# only calls that can wait out the 30-a-minute limit without a customer waiting too.
start = time.time()
with ThreadPoolExecutor(4) as pool:
    played = list(pool.map(play, CASES))
    checked = list(pool.map(lambda x: check(x[0], x[1][0]), zip(CASES, played)))
for case, (awb, log), (ok, writes) in zip(CASES, played, checked):
    print("\n".join(log))
    print("  TMS     ", writes or "no write", "-> PASS" if ok else f"-> FAIL, expected {case[4]}")
passed = sum(ok for ok, _ in checked)
print(f"\n{passed}/{len(CASES)} passed in {time.time() - start:.0f} s")
sys.exit(passed < len(CASES))
