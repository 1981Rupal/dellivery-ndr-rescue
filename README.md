# Dellivery NDR Rescue

When a cash-on-delivery parcel cannot be delivered, someone has to reach the customer before it is sent back. Each return costs the brand ₹150 to ₹200. This agent messages the customer, agrees a fix in English, Hinglish, Hindi or Tamil, and saves it to Dellivery's TMS. The ops desk sees every chat and can take over at any time.

**[Open the live app](https://dellivery-ndr-rescue-pi-six.vercel.app)** · [Watch the demo](https://dellivery-ndr-rescue-pi-six.vercel.app/demo.mp4) · [Architecture](ARCHITECTURE.md) · [Discovery note](docs/discovery.md)

![The ops console. A customer writes in Hinglish, corrects their address and books a new slot. The shipment panel shows the new address and the old one.](docs/images/console.jpg)
<sub>All data in these pictures is TMS sandbox data, with test replies typed by us.</sub>

## Demo video, 5 minutes
[Watch it here](https://dellivery-ndr-rescue-pi-six.vercel.app/demo.mp4), with captions. It was recorded on a local copy of this app, with test data and scripted replies.

| Time | What it shows | Time | What it shows |
|---|---|---|---|
| 0:00 | The problem | 2:58 | A person takes over |
| 0:23 | The ops console | 3:15 | Rules per brand |
| 0:43 | Booking a new slot in Hinglish | 3:26 | Scoring the agent, also on your own chats |
| 1:16 | Fixing an address and pincode | 3:57 | Results against the client's goals |
| 1:43 | Discounts, "away until Tuesday", STOP | 4:13 | Why it never books twice, and what AI may do |
| 2:14 | The voice call, in Tamil | 4:48 | Every requirement |

## Try it in two minutes
1. Open the [live app](https://dellivery-ndr-rescue-pi-six.vercel.app). There is no login.
2. Click **New test shipment**, pick a reason and a language, and create it.
3. Reply in the **Customer's phone** tab. For example: `parso shaam ko bhej do`, then `haan`.
4. Open the **Shipment** tab. The new slot is there, and it is saved in the TMS.

Worth trying next: a five-digit pincode, `I'll pay online if you give 10% off`, `I am away until Tuesday`, `STOP`, the [voice call](#try-the-voice-call), or **Take over** and write to the customer yourself.

### What to do to see something update
| To see | Do this | Look here |
|---|---|---|
| One delivery get fixed | **New test shipment**, then reply as the customer and say "yes" | **Shipment** tab, and the timeline in the chat |
| The voice call | **New test shipment**, then **Call the customer**, and answer | **Customer's phone**, with sound on. [Steps](#try-the-voice-call) |
| Your own failed delivery | Call the [test hooks](#your-own-shipments) with its AWB and your TMS key | **Inbox**, with the source set to **Test runs** |
| Your own chats scored | **Quality**, then **Test the agent on your own chats** | The same page. It names your file and the time it ran |
| A brand's rules change | **Brands**, change a setting and save | The next message in a pilot chat or a **New test shipment** for that brand. Test-hook chats always use the shipped settings |
| The pilot numbers move | In the **Inbox** with the source set to **Pilot**, open a chat and reply in **Customer's phone** | The numbers at the top |

Files uploaded on **Quality** are only scored. They never change the inbox or the TMS. The console has the same steps under **How to test**.

The live console is a shared demo on sandbox data. The pilot customers' replies were scripted by us as a test, so the numbers show the app working, not how real customers behave. Anyone can use the console, so another visitor may have changed a chat or a brand setting.

## What stands out
- **It never books twice, even when the TMS loses its reply.** One saved row per change, a key made from the change itself, and a check of the shipment before a first booking. [The five guards](ARCHITECTURE.md#never-booking-twice).
- **Nothing is saved without a "yes",** in chat or on a call. "Yes, but I'm away" does not count. STOP is the one exception, and takes effect at once.
- **It never invents an offer.** Every sentence it sends is fixed text. Ask for 10% off inside another request, and it refuses that part aloud before going on.
- **It listens for what does not suit.** "I am away until Tuesday" rules out every day up to Tuesday. "Some other day" drops the day being discussed.
- **The call and the chat are one agent.** A key press sends an ordinary chat message, so every safety rule applies to both. The customer can call too. Tamil speaks on any device.
- **You can test it on your own chats.** Upload them on **Quality**, get a score, and read every conversation, misses first.
- **It knows when to stop.** After three misunderstandings, a TMS failure, a request for a person, or no day that suits, the ops desk takes over.

![The Brands page: one table with allowed actions, languages, tone and support contact for each brand.](docs/images/brands.jpg)

## Every requirement, and where to see it
| Requirement | What we built | See it |
|---|---|---|
| M1 Discovery note | Users, process, metrics, scope, risks | [docs/discovery.md](docs/discovery.md) |
| M2 TMS integration | Retries with backoff, one shared limit of 30 requests a minute, pagination, idempotent writes | [app/tms/](app/tms), [how it works](ARCHITECTURE.md#never-booking-twice) |
| M3 Conversation agent | A different opening for each of the five failure reasons. English, Hinglish, Hindi, Tamil. New slot, address with pincode check and landmark, prepaid, return. Reads back, sends one reminder, closes politely | **New test shipment** |
| M4 Write-back and timeline | Every message, decision and TMS result, in order | Any chat in the **Inbox**, and its **Shipment** tab |
| M5 Ops console | Live list, filters, human takeover, contacted, resolved, rescued %, time to resolve | **Inbox** and **Results** |
| M6 Safety | Details masked before AI and in logs, no refunds or discounts, STOP | Type `STOP` or `give me 10% off` |
| G1 Eval harness, ₹ per rescue | 300 samples scored by outcome, action and language, plus four safety rules | **Quality**, and **Results** for the cost |
| G2 Settings per brand | Allowed actions, languages, tone, support contact | **Brands** |
| Bonus: pincode check | Asked of the TMS before an address is saved | Give an address with `560999` |
| Bonus: Hindi and Tamil script | Understood and written, in chat and on the call | **New test shipment** in Hindi or Tamil |
| Bonus: outbound voice call | Rings the customer who ignores the reminder, speaks, takes keys and books | [Try the voice call](#try-the-voice-call) |

**Good to know**
- The call rings on the customer's chat page, not on a phone line.
- No Tamil speaker has checked the Tamil wording yet. A speech recogniser matched the recordings 95% on average.
- The AI fallback is tested with a stand-in, not yet with a real key. The app works without it.
- 300 of 300 is a regression test on samples we tuned on, not accuracy on real customers.
- "Rescued" means the TMS accepted a fix. The parcel still has to be delivered.
- Cost per rescue is an estimate, at ₹0.115 for each WhatsApp message (`MESSAGE_INR`). The demo sends none.

### Try the voice call
1. In the console, click **New test shipment** and open its chat.
2. Click **Call the customer**. The phone rings under **Customer's phone**. Turn your sound on.
3. Answer, press a key for a slot, listen to the read-back, then press 1 to confirm.
4. The booking, and every key pressed, appears in the timeline.

The customer can also start the call, with the **Call** button at the top of their chat. **Call again** rings them after a finished call. It tells them what is booked, and never books a second time.

Without any click, the agent calls by itself when a customer ignores the reminder: once, and only between 9 am and 9 pm for pilot customers.

## Test it with your own data
There are two kinds of data, and they go in different places.

| | Shipments | Conversations |
|---|---|---|
| What it is | Deliveries that failed, like `ndr_events.jsonl` | What customers wrote, with the right answer, like `sample_conversations.jsonl` |
| Where it comes from | The TMS, through its API. There is no upload | A file you upload on **Quality** |
| What happens | A chat starts, and the fix is saved in the TMS | The agent plays each chat and gets a score |
| What it changes | The Inbox and the TMS | Nothing: it is a test |
| Limit | The pilot group is 300 customers (`MAX_CONTACTS`). Test shipments and test hooks are not limited | 2,000 chats and 2 MB a file |

The pilot group is small on purpose, so a mistake cannot message everyone. When it is full, new failures stay with the ops desk, and nobody already in it is replaced. A larger `MAX_CONTACTS` lets the next check pick up more.

### Your own shipments
Call the test hooks with an AWB and the TMS key it belongs to. The app reads that failed delivery from the TMS, so there is nothing to upload.

| Request | Body | Returns |
|---|---|---|
| `POST /api/eval/conversations` | `{"awb", "tms_api_key"}` | `{"conversation_id", "messages": [{"text"}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text"}` | `{"messages": [{"text"}]}`, once any TMS write has finished |

```bash
APP=https://dellivery-ndr-rescue-pi-six.vercel.app
curl -X POST $APP/api/eval/conversations -H "content-type: application/json" \
  -d '{"awb": "YOUR_AWB", "tms_api_key": "YOUR_KEY"}'
curl -X POST $APP/api/eval/conversations/CONVERSATION_ID/messages -H "content-type: application/json" \
  -d '{"text": "kal shaam ko bhej do"}'
```
These chats appear in the console under **Test runs** and are left out of the pilot numbers. The agent always answers them: brand settings and **Take over** in the shared console do not affect them.

### Your own scripted conversations
Open **Quality**, then **Test the agent on your own chats**. You get the score, any safety rule broken, and every conversation to open and read, misses first. The page shows the file format. Every chat is played as if sent on Monday 28 December 2026, so results do not change from day to day: "tomorrow" and "Tuesday" are both `day_offset` 1. Nothing is saved and the TMS is not contacted.

![The Quality page: 300 of 300 sample conversations, with the safety rules and results by action and language.](docs/images/quality.jpg)

**Read 300 of 300 as a regression test, not as accuracy on real customers.** The rules were tuned on these same samples, which are repetitive.

## Run it on your machine
You need Python 3.12 or later.
```bash
git clone https://github.com/1981Rupal/dellivery-ndr-rescue && cd dellivery-ndr-rescue
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```
Get a TMS sandbox key and put it in `.env` as `TMS_API_KEY`. On Windows, run this in Git Bash.
```bash
curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants -H "content-type: application/json" -d '{"name":"me"}'
```
Start it and open http://127.0.0.1:8000. It uses a local SQLite file, so no database is needed.
```bash
uvicorn app.main:app --env-file .env
```
Every setting is explained in [.env.example](.env.example).

### No login needed
The console opens directly, on the live app and on your machine, because it holds sandbox data only (`OPEN_CONSOLE=1`). Without that setting it asks for `OPS_PASSWORD`. A customer chat, `/c/<id>`, opens with its random link.

### Tests
| Command | What it checks |
|---|---|
| `python -m pytest` | 330 tests: conversations, and end to end against a fake TMS that fails and loses replies |
| `python -m evals.run` | The 300 sample conversations and four safety rules |
| `python scripts/smoke.py [app url]` | 8 customers through a running app, with each result checked in the real TMS sandbox |

### Deploy your own copy
1. Import the repository in Vercel. `vercel.json` sets the region, time limit and schedule.
2. Set `TMS_API_KEY`, `OPS_PASSWORD` (or `OPEN_CONSOLE=1` for a public demo), `CRON_SECRET`, `EVAL_HOOKS=1` and `MAX_CONTACTS=300`.
3. Under **Storage**, add Neon in Singapore, which sets `DATABASE_URL`. Then redeploy.
4. Check it with `python scripts/smoke.py https://your-app.vercel.app`.

## AI usage log
| Tool | Used for |
|---|---|
| Claude Code (Claude Opus 5.6 and 5.5) | Most of the code, tests, docs and UI, reading the brief and dataset, probing the TMS sandbox, and deployment |
| Claude API, inside the product | Optional fallback that classifies a masked message. It never writes to customers or to the TMS |

What checking the AI's work changed:
- **Probing the real sandbox** showed that a new idempotency key books a second time, which the TMS docs do not mention. The app now reads the shipment before a first booking.
- **Trying unscripted chats** exposed errors the samples missed. One saved a delivery time inside an address. Another answered "when will I get my order?" with "already recorded". Both are now tests.
- **A judge agent, then a reviewer agent,** played customers who do not follow a script. They found ordinary yeses rejected, a day the customer had ruled out being offered for booking, missed opt-outs, and an old booking that could be retried after the customer chose a return. Each cause was fixed and turned into tests.
- **Measuring on new wording:** each batch below was written before it was run. The same AI wrote the batches and the rules, so this shows progress, not accuracy on real customers.

  | Batch of new conversations | Right on the first run |
  |---|---|
  | First | 67 of 76 |
  | Second | 45 of 54 |
  | Third | 49 of 50 |
  | A second judge review | 103 of 113 (65 of 67 ordinary chats, 38 of 46 awkward ones) |

  That second review also found that a "too many requests" answer from the TMS was treated as a failure, and that "yes, I'm away" counted as a yes. Both are fixed and tested.

- **Using the live app** showed the agent repeating its full question when a customer gave only a day. It now asks only for what is missing.
- **Reviewing by hand** led to a full redesign of the first console.

## Credits
The Tamil recordings in `static/voice/ta` were made with [Indic Tiny TTS: Tamil](https://huggingface.co/sulabhkatiyar/indic-tiny-tts-tamil) by Sulabh Katiyar ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), trained on the [Rasa](https://huggingface.co/datasets/ai4bharat/Rasa) dataset by AI4Bharat (CC BY 4.0: Varadhan, Sankar, Raju and Khapra, INTERSPEECH 2024). `scripts/record_voice.py` makes them.
