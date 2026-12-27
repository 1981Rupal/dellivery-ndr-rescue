# Dellivery NDR Rescue

An agent that messages customers after a failed delivery, agrees a fix in English, Hinglish, Hindi or Tamil, and saves it to the TMS. The ops desk watches every chat and can take over.

**Live:** https://dellivery-ndr-rescue-pi-six.vercel.app
**Docs:** [Architecture](ARCHITECTURE.md), [Discovery note](docs/discovery.md)

## Setup
Python 3.12 or later.
```bash
git clone https://github.com/1981Rupal/dellivery-ndr-rescue && cd dellivery-ndr-rescue
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```
Get a TMS sandbox key and put it in `.env` as `TMS_API_KEY`:
```bash
curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants -H "content-type: application/json" -d '{"name":"me"}'
```
Start the app, then open http://127.0.0.1:8000/ops:
```bash
uvicorn app.main:app --env-file .env
```

## Test logins
| Where | Login |
|---|---|
| Ops console on your machine, `/ops` | Password `localtest` (from `.env.example`) |
| Ops console on the live link | Password sent with the submission |
| Customer chat, `/c/<id>` | None. The link itself is the key |

To try it: sign in, click **New test shipment**, and answer as the customer in the **Customer's phone** tab.

## Test hooks
Enabled by `EVAL_HOOKS=1`.

| Request | Body | Returns |
|---|---|---|
| `POST /api/eval/conversations` | `{"awb", "tms_api_key"}` | `{"conversation_id", "messages": [{"text"}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text"}` | `{"messages": [{"text"}]}`, after any TMS write |

## Test with your own data
**Your own shipments, on the live link.** Nothing needs uploading or setting up. For each shipment, call the first hook with its AWB and the TMS key it belongs to. The app reads the failed delivery from the TMS, so any brand, reason or customer works, and missing fields are filled in.
```bash
curl -X POST https://dellivery-ndr-rescue-pi-six.vercel.app/api/eval/conversations \
  -H "content-type: application/json" -d '{"awb": "YOUR_AWB", "tms_api_key": "YOUR_KEY"}'
curl -X POST https://dellivery-ndr-rescue-pi-six.vercel.app/api/eval/conversations/CONVERSATION_ID/messages \
  -H "content-type: application/json" -d '{"text": "kal shaam ko bhej do"}'
```
Then read the result in the TMS with `GET /v1/shipments/YOUR_AWB`. The chats also appear in the console when you switch **Pilot** to **Test runs**.

**Your own scripted conversations.** In the console, open **Quality**, then **Test your own file**. The page shows the format, the score, every miss, and any safety rule broken. Nothing is saved, and the TMS is not contacted. The same check from a terminal:
```bash
python -m evals.run your_file.jsonl
```

## Feature status
| Requirement | Status |
|---|---|
| M1 Discovery note | Done |
| M2 TMS integration | Done: retries, backoff, shared rate limit, pagination, idempotent writes |
| M3 Conversation agent | Done: all five failure reasons, four languages, read-back, one reminder |
| M4 Write-back and timeline | Done |
| M5 Ops console | Done: filters, conversation view, takeover, metrics, reminder and sync buttons |
| M6 Safety | Done: masking, no promises, STOP |
| G1 Eval harness, ₹ per rescue | Done: runs live on the Quality page, also on an uploaded file. The cost excludes WhatsApp fees until `MESSAGE_INR` is set |
| G2 Config per brand | Done on the Brands page: tone, allowed actions, languages, support contact. `app/brands.json` holds the starting values |
| Bonus: pincode serviceability | Done |
| Bonus: Hindi and Tamil script | Done |
| Bonus: voice call | Not built |
| LLM fallback | Built, not yet run with a real key. Without a key the agent asks again, then hands over |
| TMS webhook | Receiver built, not yet registered with the TMS. Polling covers it |

## Tests
```bash
python -m pytest            # unit and end to end, against a fake TMS that fails and loses replies
python -m evals.run         # the 300 sample conversations; add --llm to use the model
python scripts/smoke.py     # 8 customers through the running app, checked in the real TMS
```
The rules score 300 of 300 on the samples with no LLM calls. They were tuned on that same, repetitive set, so read it as a regression test and not as accuracy on real customers.

## Deploy (Vercel and Neon)
1. Import this repository in Vercel. `vercel.json` sets the region, time limit and schedule.
2. Set `TMS_API_KEY`, `OPS_PASSWORD`, `CRON_SECRET`, `EVAL_HOOKS=1` and `MAX_CONTACTS=300`.
3. Under **Storage**, add Neon in Singapore, which sets `DATABASE_URL`. Then redeploy.
4. Check it: `python scripts/smoke.py https://your-app.vercel.app`

## AI usage log
AI tools were allowed, and most of this code was written with one.

| Tool | Used for |
|---|---|
| Claude Code (Claude Opus 5.6 and 5.5) | Reading the brief and dataset, design proposals, most of the code, tests and docs, probing the sandbox, UI |
| Claude API, inside the product | Optional fallback that classifies masked messages. It never writes to customers |

How the output was checked:
- **Automated tests**, including lost TMS replies, random 500s and two copies of the app racing.
- **The real sandbox.** Probing it showed that a new idempotency key books a second time, which the docs do not say. The design changed because of it: the shipment is now read before a first booking.
- **Unscripted chats.** Trying messy phrasings exposed errors the samples missed, such as a delivery time saved inside an address. Those cases are now tests.
- **Review by hand.** The first console was rejected and redesigned.
