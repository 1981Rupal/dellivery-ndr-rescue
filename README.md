# Dellivery NDR Rescue

When a cash-on-delivery parcel cannot be delivered, someone has to reach the customer before it is sent back. Each return costs the brand ₹150 to ₹200. This agent messages the customer, agrees a fix in English, Hinglish, Hindi or Tamil, and saves it to Dellivery's TMS. The ops desk sees every chat and can take over at any time.

**[Open the live app](https://dellivery-ndr-rescue-pi-six.vercel.app)** · [Architecture](ARCHITECTURE.md) · [Discovery note](docs/discovery.md)

![The ops console. A customer writes in Hinglish, corrects their address and books a new slot. The shipment panel shows the new address and the old one.](docs/images/console.jpg)
<sub>All data in these pictures is TMS sandbox data, with test replies typed by us.</sub>

## Try it in two minutes
1. Open the [live app](https://dellivery-ndr-rescue-pi-six.vercel.app) and sign in. The password is `[removed]`.
2. Click **New test shipment**, pick a reason and a language, and create it.
3. Reply in the **Customer's phone** tab. For example: `parso shaam ko bhej do`, then `haan`.
4. Open the **Shipment** tab. The new slot is there, and it is saved in the TMS.

Worth trying next: a five-digit pincode, `give me 10% off`, `mera order kab aayega?`, `STOP`, or **Take over** and write to the customer yourself.

### What to do to see something update
| To see | Do this | Look here |
|---|---|---|
| One delivery get fixed | **New test shipment**, then reply as the customer and say "yes" | **Shipment** tab, and the timeline in the chat |
| The voice call | **New test shipment**, then **Call the customer**, and answer | **Customer's phone**, with sound on. [Steps](#try-the-voice-call) |
| Your own failed delivery | Call the [test hooks](#your-own-shipments) with its AWB and your TMS key | **Inbox**, with the source set to **Test runs** |
| Your own chats scored | **Quality**, then **Test your own file** | The same page. It names your file and the time it ran |
| A brand's rules change | **Brands**, change a setting and save | The next message in a pilot chat or a **New test shipment** for that brand. Test-hook chats always use the shipped settings |
| The pilot numbers move | In the **Inbox** with the source set to **Pilot**, open a chat and reply in **Customer's phone** | The numbers at the top |

Files uploaded on **Quality** are only scored. They never change the inbox or the TMS. The console has the same steps under **How to test**.

The live console is a shared demo on sandbox data. The pilot customers' replies were scripted by us as a test, so the numbers show the app working, not how real customers behave. Anyone can use the console, so another visitor may have changed a chat or a brand setting.

## What it does
- **Handles all five failure reasons:** not reachable, address issue, wants it later, refused, cash not ready.
- **Fixes the delivery in the chat:** a new slot, a corrected address with a pincode check, a switch to prepaid, or a return.
- **Asks before it acts.** It reads the change back, and nothing is saved without a "yes". STOP is the one exception, and takes effect at once.
- **Listens for what does not suit.** "I won't be home tomorrow, come on Wednesday" is read as Wednesday.
- **Never books twice,** even when the TMS fails or its reply is lost. [How that works](ARCHITECTURE.md#never-booking-twice).
- **Never invents an offer.** Every sentence the agent sends is fixed text. AI may only help to understand a message.
- **Knows when to stop.** After three misunderstandings, a TMS failure, a request for a person, or something the brand does not allow, the ops desk takes over.

![The Brands page: one table with allowed actions, languages, tone and support contact for each brand.](docs/images/brands.jpg)

## Feature status
| Requirement | Status |
|---|---|
| M1 Discovery note | ✅ [docs/discovery.md](docs/discovery.md) |
| M2 TMS integration | ✅ Retries with backoff, shared rate limit, pagination, idempotent writes |
| M3 Conversation agent | ✅ Five reasons, four languages, read-back, one reminder, then one call |
| M4 Write-back and timeline | ✅ Every message, decision and TMS result, in order |
| M5 Ops console | ✅ Filters, takeover, ops actions, headline numbers |
| M6 Safety | ✅ PII masking, no promises, STOP |
| G1 Eval harness and ₹ per rescue | ✅ Runs live on the **Quality** page, also on your own file |
| G2 Settings per brand | ✅ **Brands** page: allowed actions, languages, tone, support contact |
| Bonus: pincode serviceability | ✅ |
| Bonus: Hindi and Tamil script | ✅ |
| Bonus: outbound voice call | ✅ Rings the customer's chat page if they ignore the reminder. It speaks, takes key presses and books. [How to try it](#try-the-voice-call). It does not dial a phone number |

**Known limits**
- The call rings on the customer's chat page while it is open. Dialling a real number needs a phone provider account.
- Tamil is recorded, so it plays on any device. A speech recogniser matched the recordings 95% on average (lowest 84%), but no Tamil speaker has checked the Tamil wording yet.
- English and Hindi use the voice of the customer's browser. If the device has none, the page says so and shows the same words and keys to read.
- The chat is a WhatsApp-style web page, not WhatsApp itself.
- The AI fallback is built and tested with a stand-in, but has not run with a real key. Without a key, the agent asks again and then hands over.
- New shipments arrive by polling every 15 minutes, and contact stops at the `MAX_CONTACTS` cap. The webhook receiver is built but not registered with the TMS.
- Rules cannot know every phrasing. When unsure, the agent asks again, and the read-back is the safety net.
- The console has one shared password and no limit on sign-in attempts. That suits a public sandbox demo, not a real rollout.
- Cost per rescue is an estimate. It counts every message sent at ₹0.115, WhatsApp's published fee in India before GST (set `MESSAGE_INR` to change it), plus any AI use. The demo itself sends nothing over WhatsApp.
- "Rescued" means the TMS accepted a fix. The parcel still has to be delivered.

### Try the voice call
1. In the console, click **New test shipment** and open its chat.
2. Click **Call the customer**. The phone rings under **Customer's phone**. Turn your sound on.
3. Answer, press a key for a slot, listen to the read-back, then press 1 to confirm.
4. The booking, and every key pressed, appears in the timeline.

The customer can also start the call, with the **Call** button at the top of their chat. **Call again** rings them after a finished call. It tells them what is booked, and never books a second time.

Without any click, the agent calls by itself when a customer ignores the reminder: once, and only between 9 am and 9 pm for pilot customers.

## Test it with your own data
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
Open **Quality**, then **Test your own file**. You get the score, any safety rule broken, and every conversation to open and read, misses first. The page shows the file format. Nothing is saved and the TMS is not contacted.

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

### Test logins
| Where | Login |
|---|---|
| Console on your machine | Password `localtest` |
| Console on the live app | Password `[removed]` |
| Customer chat, `/c/<id>` | None: the link is random and works as the key |

### Tests
| Command | What it checks |
|---|---|
| `python -m pytest` | 328 tests: conversations, and end to end against a fake TMS that fails and loses replies |
| `python -m evals.run` | The 300 sample conversations and four safety rules |
| `python scripts/smoke.py [app url]` | 8 customers through a running app, with each result checked in the real TMS sandbox |

### Deploy your own copy
1. Import the repository in Vercel. `vercel.json` sets the region, time limit and schedule.
2. Set `TMS_API_KEY`, `OPS_PASSWORD`, `CRON_SECRET`, `EVAL_HOOKS=1` and `MAX_CONTACTS=300`.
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
