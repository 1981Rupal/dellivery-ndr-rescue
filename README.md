# Dellivery NDR Rescue

An agent that contacts customers after a failed delivery, agrees a fix in English, Hinglish, Hindi or Tamil, and writes it to the TMS. Ops can watch and take over.

```
TMS --poll/webhook--> service.py --> agent.py (rules decide) --> chat page /c/<id>
 ^                       |               |
 |                       |               +--> llm.py (masked, only when rules are unsure)
 +--tms/client.py <------+--> store.py (state, timeline, writes) --> console /ops
```

## Run
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
curl -X POST $TMS/v1/sandbox/tenants -H 'content-type: application/json' -d '{"name":"me"}'   # get a key
TMS_API_KEY=... OPS_PASSWORD=... EVAL_HOOKS=1 uvicorn app.main:app
python -m pytest            # unit and end-to-end, against a fake TMS that fails
python -m evals.run         # 300 sample conversations; add --llm to use the model
python scripts/smoke.py     # 8 customers through the running app, checked in the real TMS
```
Console: `/ops`, signing in with `OPS_PASSWORD`. **New test shipment** creates a failed delivery you can answer as the customer. All settings are in `.env.example`.

## Deploy (Vercel and Neon)
1. In Vercel, import this repository. `vercel.json` sets the region, time limit and schedule.
2. Under **Storage**, add **Neon** (Singapore, next to the app). It fills in `DATABASE_URL`.
3. Set `TMS_API_KEY`, `OPS_PASSWORD`, `CRON_SECRET` (a long random string), `EVAL_HOOKS=1` and `MAX_CONTACTS=300`, then redeploy.
4. Check it: `python scripts/smoke.py https://your-app.vercel.app`

Vercel keeps no process running, so nothing important lives in memory. Chat locks and the TMS rate limit are database rows shared by all copies, and `/api/cron/tick` runs reminders, retries and polling every 15 minutes. The TMS webhook covers the time between polls. Anywhere else, the `Dockerfile` runs the same app with those jobs as background loops.

## Decisions
- **Code decides, the model classifies.** Rules handle most messages for free. The LLM returns a fixed schema and never writes to customers or to the TMS.
- **No double reschedule.** The write is saved first, with a unique (tenant, NDR, action) row and a key derived from it. Every retry reuses that key. If the outcome is unknown, the customer is not told "done", and a background job retries.
- **The TMS has the last word.** Before the first re-attempt or return for an NDR, the shipment is read. If the same booking is already there it counts as done; if a different one is, ops decide. This holds even if our database is wiped, and it is skipped on retries of our own write.
- **Bounded waits.** TMS calls give up after about 25 seconds, so a customer is never left hanging; the write is finished later with the same key.
- **STOP** is matched locally before any LLM and also binds human agents. Pilot customers are suppressed by hashed phone number. Test conversations are suppressed per shipment, as the TMS does, because every generated sandbox NDR has the same phone.
- **PII.** Names, phones, addresses and pincodes are masked before the LLM and kept out of logs. The database holds them because the desk needs them.
- **Eval conversations** store the caller's TMS key so they survive a restart, and are left out of the metrics.

## Evaluation
The rules score 300/300 on the samples with no LLM calls. They were tuned on that same set and it is highly templated, so treat it as a regression test and not as expected accuracy on real customers.

Against the real sandbox (26 Dec), 11 conversations through `/api/eval` covering every failure reason and all four languages each left exactly the expected TMS events, with the slowest reply at 2.3 s.

Cost per rescue counts LLM tokens and `MESSAGE_INR`. That fee defaults to 0 for the web chat; set it to the real WhatsApp rate before quoting a figure.
