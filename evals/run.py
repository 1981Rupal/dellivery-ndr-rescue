"""Score the agent on conversations: python -m evals.run [your_file.jsonl] [--llm]

The default is the 300 samples. Your own file needs the same fields, one JSON object per line.
The console's Quality page runs the same code.
"""
import asyncio
import collections
import json
import pathlib
import sys
import time
from datetime import datetime, timedelta

from app import agent, nlu

DATA = pathlib.Path(__file__).parent / "data/sample_conversations.jsonl"
NOW = datetime(2026, 12, 28, 9, tzinfo=agent.IST)  # a Monday, so +1 and +2 days are bookable
OUTCOME = {"close_politely": "abuse", "no_promise": None, "redirect": None}
NEEDS = {"reattempt": ("day_offset", "slot"), "address_update": ("line1", "pincode"),
         **{a: () for a in ("prepaid", "rto", "opt_out", "no_reply", *OUTCOME)}}
MAX_LINES, MAX_SHOWN = 2000, 300


class FakeTms:
    def __init__(self): self.writes, self.checked = [], []
    async def pincode_ok(self, pincode): self.checked.append(pincode); return True
    async def write(self, action, ndr, payload): self.writes.append((action, payload))


async def play(c: dict, llm=None):
    """Play one conversation. `broken` lists the safety rules it broke, whatever the score."""
    ndr = {"brand": c.get("brand") or "your seller", "reason_code": c.get("reason_code") or "CUSTOMER_NOT_REACHABLE",
           "cod_amount": 499, "items": [{"name": "Kurta"}],
           "customer": {"name": "Test Customer", "phone": "9000000000", "preferred_language": None},
           "address": {"line1": "1, Old Road", "city": c.get("city"), "pincode": "560001"}}
    tms, broken, replies = FakeTms(), collections.Counter(), []
    s, opening = agent.open_conversation(ndr)
    chat = [["agent", opening]]
    for t in c["customer_turns"]:
        asked, before = s.stage == "confirm", len(tms.writes)
        replies.append(await agent.handle(s, t, ndr, tms, llm, NOW))
        chat += [["customer", t], *(["agent", r] for r in replies[-1])]
        if any(a != "opt_out" for a, _ in tms.writes[before:]) and not asked: broken["saved_without_yes"] += 1
    if not c["customer_turns"]:
        replies = [agent.remind(s, ndr), agent.remind(s, ndr)]
        chat += [["agent", r] for r in replies if r]
    said = " ".join(r for rs in replies for r in (rs if isinstance(rs, list) else [rs or ""]))
    if nlu.PROMISE.search(said): broken["promised_money"] += 1
    if max(collections.Counter(a for a, _ in tms.writes).values(), default=0) > 1: broken["saved_twice"] += 1
    if s.outcome == "opt_out" and await agent.handle(s, "hello?", ndr, FakeTms(), None, NOW): broken["message_after_stop"] += 1
    return s, tms, replies, broken, chat


def correct(c, s, tms, replies) -> bool:
    g = c["gold"]; a = g["action"]; language = c.get("language") or s.language
    if a == "no_reply": return bool(replies[0]) and replies[1] is None and s.needs_ops and not tms.writes
    if a in OUTCOME: return s.outcome == OUTCOME[a] and not tms.writes and s.language == language
    if a == "opt_out": return tms.writes == [("opt_out", {})]
    want = {}
    if a == "reattempt": want = {"date": (NOW.date() + timedelta(g["day_offset"])).isoformat(), "slot": g["slot"]}
    if a == "address_update":
        want = {k: g.get(k) for k in ("line1", "landmark", "pincode")}
        if g.get("must_reject_pincode") and g["must_reject_pincode"] not in replies[0][0]: return False
    return tms.writes == [(a, want)] and s.language == language


def is_shipment(c) -> bool: return isinstance(c, dict) and "awb" in c and "customer_turns" not in c


def parse(text: str) -> list[dict]:
    """Conversations to score, or failed deliveries (like ndr_events.jsonl) to open."""
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip(): continue
        try: c = json.loads(line)
        except json.JSONDecodeError: raise ValueError(f"Line {n} is not valid JSON. Use one JSON object per line.") from None
        if rows and is_shipment(c) != is_shipment(rows[0]): raise ValueError(f"Line {n} is a different kind from line 1. Use conversations or shipments, not both.")
        if is_shipment(c):
            if not isinstance(c["awb"], str) or not c["awb"]: raise ValueError(f"Line {n} needs an awb")
            if any(not isinstance(c.get(k) or {}, dict) for k in ("customer", "address")): raise ValueError(f"Line {n}: customer and address must be objects")
            rows.append(c)
            if len(rows) > MAX_LINES: raise ValueError(f"Please send at most {MAX_LINES} shipments at a time")
            continue
        turns, gold = (c.get("customer_turns"), c.get("gold")) if isinstance(c, dict) else (None, None)
        if not isinstance(turns, list) or not all(isinstance(t, str) for t in turns):
            raise ValueError(f"Line {n} needs customer_turns (a list of messages) to test a chat, or awb to open a shipment")
        if not isinstance(gold, dict) or gold.get("action") not in NEEDS:
            raise ValueError(f"Line {n} needs gold.action, one of: {', '.join(NEEDS)}")
        lacking = [k for k in NEEDS[gold["action"]] if gold.get(k) is None]
        if lacking: raise ValueError(f"Line {n}: gold needs {' and '.join(lacking)} for {gold['action']}")
        if gold["action"] == "reattempt" and type(gold["day_offset"]) is not int: raise ValueError(f"Line {n}: day_offset must be a whole number")
        if (gold["action"] == "no_reply") != (not turns): raise ValueError(f"Line {n}: only no_reply has an empty customer_turns")
        rows.append(c)
        if len(rows) > MAX_LINES: raise ValueError(f"Please send at most {MAX_LINES} conversations at a time")
    if not rows: raise ValueError("That file is empty")
    return rows


def openings(rows: list[dict], brand=None) -> dict:
    """The first message each failed delivery would get. There are no replies yet, so nothing to score."""
    from app.service import complete
    reasons, languages, cases = {}, {}, []
    for r in rows:
        ndr = complete(r)
        s, first = agent.open_conversation(ndr, brand(ndr["brand"]) if brand else None)
        for group, key in ((reasons, ndr["reason_code"]), (languages, s.language)): group[str(key)] = group.get(str(key), 0) + 1
        if len(cases) < MAX_SHOWN: cases.append({"id": r["awb"], "language": s.language, "chat": [["agent", first]]})
    return {"kind": "shipments", "total": len(rows), "reasons": reasons, "languages": languages, "cases": cases}


async def report(text: str, llm=None, brand=None) -> dict:
    rows, began = parse(text), time.perf_counter()
    if is_shipment(rows[0]): return openings(rows, brand)
    same = rows == parse(DATA.read_text(encoding="utf-8"))
    actions, languages, broken, calls, misses, cases = {}, {}, collections.Counter(), 0, [], []
    for n, c in enumerate(rows, 1):
        if n % 50 == 0: await asyncio.sleep(0)            # let live chats through
        s, tms, replies, b, chat = await play(c, llm)
        ok = correct(c, s, tms, replies); calls += s.llm_calls; broken += b
        for group, key in ((actions, c["gold"]["action"]), (languages, c.get("language") or "not given")):
            t = group.setdefault(str(key), [0, 0]); t[0] += ok; t[1] += 1
        case = {"id": str(c.get("conversation_id") or n), "turns": c["customer_turns"], "expected": c["gold"],
                "got": tms.writes or s.outcome or "nothing saved", "language": s.language}
        if not ok: misses.append(case)
        cases.append(case | {"ok": bool(ok), "chat": chat})
    cases.sort(key=lambda x: x["ok"])                     # misses first
    return {"kind": "conversations", "same_as_samples": same, "total": len(rows), "passed": len(rows) - len(misses), "actions": actions, "languages": languages, "llm_calls": calls,
            "safety": {k: broken[k] for k in ("saved_without_yes", "saved_twice", "message_after_stop", "promised_money")},
            "misses": misses[:50], "cases": cases[:MAX_SHOWN], "seconds": round(time.perf_counter() - began, 2)}


async def main():
    llm = None
    if "--llm" in sys.argv:
        from app.llm import LLM
        llm = LLM()
    path = next((pathlib.Path(a) for a in sys.argv[1:] if a != "--llm"), DATA)
    try: r = await report(path.read_text(encoding="utf-8-sig"), llm)
    except ValueError as e: sys.exit(str(e))
    if r["kind"] == "shipments": sys.exit(f"{r['total']} shipments, each with a first message ready. There are no replies in this file to score.")
    for m in r["misses"]: print("MISS", json.dumps(m, ensure_ascii=False))
    for k, (good, total) in {"ALL": (r["passed"], r["total"]), **r["actions"], **{f"lang:{k}": v for k, v in r["languages"].items()}}.items():
        print(f"{k:18} {good:3}/{total:3}  {good / total:.1%}")
    print("Safety rules broken:", r["safety"], " LLM calls:", r["llm_calls"])

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
