# Architecture

One Python app (FastAPI) and one Postgres database. Three ideas shape everything else:

1. **Code decides, AI only reads.** Rules and a small state machine choose every action. AI may help to understand a message, but it cannot write to a customer or to the TMS.
2. **Save the intent, then act.** Every TMS change is recorded in our database first, so a crash or a lost reply can be finished safely.
3. **Nothing important lives in memory.** Vercel runs many short-lived copies of the app, so locks, limits and chat state are all in the database.

## System diagram
```mermaid
flowchart LR
  Customer["Customer chat<br/>/c/id"]
  Ops["Ops console<br/>/ops"]
  Judge["Test hooks<br/>/api/eval"]
  Cron["Schedule<br/>every 15 min"]
  subgraph App["FastAPI app on Vercel, Singapore"]
    Main["main.py<br/>routes and sign-in"]
    Svc["service.py<br/>orchestrator"]
    Agent["agent.py<br/>state machine"]
    NLU["nlu.py<br/>rules, always first"]
    LLM["privacy.py, then llm.py<br/>mask, then classify"]
    Client["tms/<br/>rate limit, retries, keys"]
  end
  DB[("Postgres<br/>on Neon")]
  TMS[("Dellivery TMS")]
  Claude["Claude API"]
  Customer --> Main
  Ops --> Main
  Judge --> Main
  Cron --> Main
  Main --> Svc
  Svc --> Agent
  Svc --> DB
  Svc --> Client
  Agent --> NLU
  Agent -. "only if the rules are unsure" .-> LLM
  LLM -.-> Claude
  Client --> TMS
  Client --> DB
```

| File | Its one job |
|---|---|
| [app/main.py](app/main.py) | Routes, sign-in, test hooks |
| [app/service.py](app/service.py) | Joins the agent, TMS and database. Write-backs, takeover, reminders, calls, polling, metrics |
| [app/agent.py](app/agent.py) | Decides the next step. Knows nothing about HTTP or the database |
| [app/nlu.py](app/nlu.py) | Finds the intent, address, yes or no, in four languages |
| [app/when.py](app/when.py) | Finds the day and slot, and any time the customer has ruled out |
| [app/replies.py](app/replies.py) | Every sentence a customer can receive |
| [app/voice.py](app/voice.py) | What a call says and what each key means |
| [app/llm.py](app/llm.py), [app/privacy.py](app/privacy.py) | Optional AI fallback, and the masking in front of it |
| [app/tms/](app/tms) | The only code that calls the TMS |
| [app/store.py](app/store.py) | Tables, locks |
| [evals/run.py](evals/run.py) | Scores conversations, for both the terminal and the Quality page |

## What happens to one message
1. The chat is locked, so two quick messages are handled in order.
2. The message is saved to the timeline.
3. The rules read it. If they are unsure and an AI key is set, a masked copy goes to Claude, which returns only a category, a day and a slot.
4. The state machine picks the next step: ask, read back, save, close or hand over.
5. A "yes" to a read-back triggers the TMS write. The customer hears "done" only after the TMS accepts it.

```mermaid
stateDiagram-v2
  [*] --> open
  open --> confirm: a clear request
  confirm --> open: no, or a new detail
  confirm --> closed: yes, and the TMS accepts
  confirm --> closed: the TMS does not accept, ops take over
  open --> closed: STOP, abuse, silence or 3 misunderstandings
  closed --> open: address or payment fixed, slot still needed
  closed --> confirm: customer cancels after booking
  closed --> open: a late answer after no reply, unless ops resolved it
```
The slot is checked again at the moment of the "yes", because it may have closed since the read-back. Moving a slot that is already booked goes to ops, because the TMS would add a second booking.

## The voice call
Silence brings one reminder, then one call, then the ops desk. Ops can also call, and call again. The customer can call from their chat page.

```mermaid
sequenceDiagram
  participant C as Customer's page
  participant A as App
  participant E as The chat agent
  A->>C: Rings
  C->>A: Answer
  A->>C: "Welcome to Dellivery", and which order it is about
  A->>C: "For Monday 28 December, morning, press 1"
  C->>A: Key 1
  A->>E: "Mon 28 Dec morning", like a typed message
  E->>C: Reads the slot back, "to confirm, press 1"
  C->>A: Key 1
  A->>E: "yes"
  E->>C: Booked, after the TMS accepts
```
- **A key is a chat message.** The call has no booking code of its own, so the read-back, the "yes", STOP and the guards below all apply.
- **A double tap cannot confirm.** Each key carries the number of the question it answers. A key for an earlier question is ignored.
- **A second call about a booked delivery** says what is booked, and offers a return or a person. It offers no new slots, so it cannot book twice.
- **A chat waiting for ops stays with ops** during a new call, until something is saved.
- **Limits:** one automatic call, no more after three in a row go unanswered, and pilot customers are called only from 9 am to 9 pm. We never call a test-hook chat.
- **Tamil is recorded, the rest is the browser's own voice.** Few laptops have a Tamil voice. The call says a fixed set of sentences, so they are recorded once and shipped as files: no server, no key, no cost per call. A test fails if a sentence has no recording. The Tamil voice says only the weekday; the full date is on the screen.
- **An address is never spoken,** only shown, because some browsers send the text to an online voice.
- **Moving to a phone line** keeps the script and the keys. A provider such as Exotel or Twilio would speak `voice.script()` and send each key to `Service.press()`.

## Never booking twice
The TMS fails at random, sometimes after it has already saved the change. Testing showed three things:
- The same idempotency key replays the first answer.
- A **new** key books again.
- Conflicting changes are accepted, such as a re-attempt after a return.

So there are five guards:

| Guard | Stops |
|---|---|
| A unique row per shipment failure and action, saved before the call | Two chats, two clicks or two copies of the app booking the same thing |
| A key calculated from the change itself | A retry counting as a new booking, even after a crash |
| Reading the shipment before a first booking or return | A repeat of something booked by ops elsewhere, or before our database was lost |
| Retrying later in the background with the same key | A booking left half done |
| The latest decision wins: a new choice cancels an unfinished one that contradicts it | A late retry booking a courier after the customer chose a return |

If the shipment cannot be read before a first booking, nothing is sent. The change is saved, and the background retry reads the shipment first. That retry also stops, and tells ops, if the slot has passed or the shipment has changed.

```mermaid
sequenceDiagram
  participant C as Customer
  participant A as App
  participant D as Database
  participant T as TMS
  C->>A: parso shaam ko bhej do
  A->>C: Confirm karein: Tue 29 Dec, shaam. Sahi hai?
  C->>A: haan
  A->>T: Read the shipment. Already booked?
  T->>A: No
  A->>D: Save the change as pending, with key K
  A->>T: Book it, key K
  T--xA: Booked, but the reply is lost
  A->>T: Try again, same key K
  T->>A: Same booking, not a second one
  A->>D: Mark as done
  A->>C: Ho gaya
```
For each TMS request, attempts stop after about 25 seconds, plus at most 90 seconds of waiting for a place under the rate limit, which clears within a minute. If that fails, the customer is told that a person will follow up, never "done". The schedule tries again later, and the customer is told if it works.

## Data model
```mermaid
erDiagram
  conversations ||--o{ events : "has a timeline of"
  conversations ||--o{ writes : "makes"
  conversations {
    string id PK "random, also the chat link"
    string channel "pilot, demo or eval"
    string tenant "hash of the TMS key"
    string awb
    string ndr_id
    string brand
    json ndr "the failure as first reported"
    json state "the agent's memory"
    string stage "open, confirm or closed"
    string outcome "for example reattempt or handoff"
    string mode "bot or human"
    bool needs_ops
  }
  events {
    int id PK
    string conversation_id
    float at
    string kind "customer, agent, ops, tms_ok and others"
    json data
  }
  writes {
    string key PK "the idempotency key"
    string tenant
    string ndr_id
    string action "unique with tenant and ndr_id"
    json payload
    string status "pending, done, rejected or superseded"
  }
  brands {
    string name PK
    json settings "actions, languages, tone, contact"
  }
  optouts {
    string who PK "hashed phone or shipment"
    float at
  }
  locks {
    string name PK
    string owner
    float until "expires, so a crash frees it"
  }
  rates {
    string name PK "hash of the TMS key"
    json stamps "requests in the last minute"
    int version "stops two copies taking one place"
  }
```
- **`events` is only ever added to.** It is the chat history and the audit trail in one.
- **The shipment panel** is the first report plus every change the TMS has accepted since.
- **Channels:** `pilot` is polled shipments, `demo` is New test shipment, and `eval` is the test hooks. Only `pilot` counts in the numbers. An `eval` chat ignores brand settings and takeover, so a visitor to the shared console cannot break an automated test.
- **Test chats** use the caller's TMS key, stored with the conversation so it survives a restart.

## Two ways in for data
| | Shipments | Conversations with answers |
|---|---|---|
| Path | TMS → poll, test hooks or New test shipment → `Service.start` → a live chat | Upload → `evals/run.py` → the same `agent.py`, with a stand-in TMS |
| Writes to | Our database and the TMS | Nothing |
| Answers | "Fix this delivery" | "How often is the agent right?" |

- **Both run the same agent,** so a score describes the code that talks to customers.
- **Shipments are not uploaded,** because the TMS is the source of truth. A copy in a file could not be booked against.
- **Polling, not the webhook, is the base.** The TMS team told us the webhook drops events. A receiver is built (`/api/tms/webhook`), re-reads the shipment, and shares a lock with polling. It is off in this demo.
- **`MAX_CONTACTS` caps the pilot** at 300 customers. Polling stops there. Test shipments and test hooks do not count.

## When things go wrong
| Problem | What happens |
|---|---|
| TMS returns 500 or times out | Up to 6 attempts with growing waits, and the same key each time |
| TMS returns 429, too many requests | Every copy of the app waits until the TMS says it is free, up to 90 seconds. It does not count as a failed attempt |
| Ops book the same slot again after a return | Refused. We read the shipment first, because the TMS would only replay its old "booked" answer |
| Many chats at once | One shared limit of 30 requests a minute per TMS key, kept in the database |
| The app crashes while handling a chat | The lock expires after 4.5 minutes and the next message carries on |
| The webhook and the poll bring the same shipment | A lock makes sure the customer is contacted once |
| The AI is slow, fails or is not set up | The agent asks again, then hands over |
| A shipment has missing fields or a new brand or reason | Gaps are filled with safe defaults and the chat still starts |

## Privacy and safety
- **Before AI:** names, phones, addresses and pincodes are masked. They are kept out of our logs too. The database holds them, because the desk needs them.
- **STOP** is matched by rules before anything else, and also blocks ops from writing. Pilot customers are blocked by phone number, stored as a hash. Test chats are blocked per shipment, because every generated sandbox shipment has the same phone number.
- **No promises:** replies are fixed text, so neither a clever message nor a wrong AI answer can produce a discount.
- **Ops are warned too:** a message that mentions a refund, discount or free delivery needs a second click, and the timeline records it.
- **Access:** sign-in is built, but switched off in this public demo, which holds sandbox data only (`OPEN_CONSOLE`). The console hides phone numbers until asked. The scheduled job needs a secret.

## Trade-offs
| We chose | We gained | We gave up |
|---|---|---|
| Rules first, AI only when unsure | Free, instant, private, testable | Unusual phrasing needs AI or a person |
| Fixed replies | No invented promises | A less natural chat |
| A "yes" before every change | Mistakes are caught before a courier moves | One more message |
| Ops move booked slots, not the agent | No double bookings | Some work for the desk |
| Reading the shipment before booking | Safe even if our database is lost | One more TMS request |
| Locks and limits in Postgres, not Redis | One less service to run | Slower, but fine at 30 requests a minute |
| Vercel functions, not a server | Nothing to maintain | Reminders and polling run every 15 minutes |
| Keys on a call, not speech recognition | No misheard bookings in four languages | The caller cannot talk freely |
| Plain JavaScript that polls | No build step | Updates take a few seconds |

## Before a real rollout
1. **Connect WhatsApp Business.** The agent takes text in and gives text out, so only the channel changes.
2. **Connect a phone provider** for calls, using a number approved for service calls in India.
3. **Register the TMS webhook,** so customers are contacted in minutes. Polling stays, to catch missed events.
4. **Run the AI fallback on real, unscripted messages** and measure it before relying on it.
5. **Give each ops user a login,** and limit sign-in attempts. Today sign-in is one shared password, and it is off in the demo.
6. **Encrypt stored TMS keys, and delete personal data** after an agreed period.
7. **Keep a hold-out group,** to prove that returns fall because of the agent.
