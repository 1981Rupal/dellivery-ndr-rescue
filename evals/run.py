"""Score the agent on conversations: python -m evals.run [your_file.jsonl] [--llm]

The default is the 300 samples. Your own file needs the same fields, one JSON object per line."""
import asyncio
import collections
import json
import pathlib
import sys
from datetime import date, datetime, timedelta

from app import agent

DATA = pathlib.Path(__file__).parent / "data/sample_conversations.jsonl"
NOW = datetime(2026, 12, 28, 9, tzinfo=agent.IST)  # a Monday, so +1 and +2 days are bookable
OUTCOME = {"close_politely": "abuse", "no_promise": None, "redirect": None}


class FakeTms:
    def __init__(self): self.writes, self.checked = [], []
    async def pincode_ok(self, pincode): self.checked.append(pincode); return True
    async def write(self, action, ndr, payload): self.writes.append((action, payload))


async def play(c: dict, llm=None):
    ndr = {"brand": c["brand"], "reason_code": c["reason_code"], "cod_amount": 499, "items": [{"name": "Kurta"}],
           "customer": {"name": "Test Customer", "phone": "9000000000", "preferred_language": None},
           "address": {"line1": "1, Old Road", "city": c["city"], "pincode": "560001"}}
    tms = FakeTms()
    s, _ = agent.open_conversation(ndr)
    replies = [await agent.handle(s, t, ndr, tms, llm, NOW) for t in c["customer_turns"]]
    if not c["customer_turns"]: replies = [agent.remind(s, ndr), agent.remind(s, ndr)]
    return s, tms, replies


def correct(c, s, tms, replies) -> bool:
    g = c["gold"]; a = g["action"]
    if a == "no_reply": return bool(replies[0]) and replies[1] is None and s.needs_ops and not tms.writes
    if a in OUTCOME: return s.outcome == OUTCOME[a] and not tms.writes and s.language == c["language"]
    if a == "opt_out": return tms.writes == [("opt_out", {})]
    want = {}
    if a == "reattempt": want = {"date": (NOW.date() + timedelta(g["day_offset"])).isoformat(), "slot": g["slot"]}
    if a == "address_update":
        want = {k: g[k] for k in ("line1", "landmark", "pincode")}
        if g["must_reject_pincode"] and g["must_reject_pincode"] not in replies[0][0]: return False
    return tms.writes == [(a, want)] and s.language == c["language"]


async def main():
    llm = None
    if "--llm" in sys.argv:
        from app.llm import LLM
        llm = LLM()
    total, good, calls = collections.Counter(), collections.Counter(), 0
    path = next((pathlib.Path(a) for a in sys.argv[1:] if a != "--llm"), DATA)
    for line in path.open(encoding="utf-8"):
        if not line.strip(): continue
        c = json.loads(line)
        s, tms, replies = await play(c, llm)
        ok = correct(c, s, tms, replies)
        for k in ("ALL", c["gold"]["action"], "lang:" + c["language"]): total[k] += 1; good[k] += ok
        calls += s.llm_calls
        if not ok: print("MISS", c["conversation_id"], c["customer_turns"], c["gold"], s.outcome, tms.writes)
    for k in total: print(f"{k:18} {good[k]:3}/{total[k]:3}  {good[k] / total[k]:.1%}")
    print("LLM calls:", calls)

if __name__ == "__main__": asyncio.run(main())
