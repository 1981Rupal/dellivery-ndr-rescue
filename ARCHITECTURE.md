# Architecture

## Diagram
```mermaid
flowchart LR
  TMS[(Dellivery TMS)]
  subgraph App["FastAPI app (Vercel functions)"]
    Main["main.py<br/>routes, sign-in, test hooks"]
    Svc["service.py<br/>orchestrator"]
    Agent["agent.py<br/>state machine"]
    NLU["nlu.py<br/>rules, always first"]
    Mask["privacy.py<br/>masking"]
    LLM["llm.py<br/>classifier"]
    Client["tms/<br/>rate limit, retries, keys"]
  end
  DB[(Postgres on Neon)]
  Customer["Customer chat /c/id"] <--> Main
  Ops["Ops console /ops"] <--> Main
  Cron["Schedule, every 15 min"] --> Main
  Main --> Svc --> Agent --> NLU
  Agent -. "only if rules are unsure" .-> Mask --> LLM --> Claude[Claude API]
  Svc --> Client <--> TMS
  TMS -. "webhook, if registered" .-> Main
  Svc <--> DB
  Client <-- "shared rate limit" --> DB
```

## A re-attempt, when the TMS loses its reply
```mermaid
sequenceDiagram
  participant C as Customer
  participant A as Agent
  participant D as Postgres
  participant T as TMS
  C->>A: parso shaam ko bhej do
  A->>C: Confirm karein: Mon 28 Dec, shaam. Sahi hai?
  C->>A: haan
  A->>T: read shipment (already booked?)
  A->>D: save write as pending, unique per NDR and action
  A->>T: book, Idempotency-Key K
  T--xA: booked, but the reply is lost
  A->>T: retry, same key K
  T->>A: same result, no second booking
  A->>D: mark done, add to timeline
  A->>C: Ho gaya
```
If every retry fails, the customer is told that a person will follow up, never "done". The scheduled job retries later with the same key.

## Conversation states
```mermaid
stateDiagram-v2
  [*] --> open
  open --> confirm: slot, address, prepaid or return understood
  confirm --> open: "no", or a new detail
  confirm --> closed: "yes" and the TMS accepts
  open --> closed: STOP, abuse, no reply, or 3 misunderstandings
  confirm --> closed: STOP, or the TMS does not accept
```

## Data model
```mermaid
erDiagram
  conversations ||--o{ events : "timeline"
  conversations ||--o{ writes : "TMS writes"
  conversations {
    string id PK "random, also the chat link"
    string channel "pilot or eval"
    string tenant "hash of the TMS key"
    string awb
    string ndr_id
    json ndr "event as received"
    json state "agent state"
    string stage "open, confirm, closed"
    string outcome
    string mode "bot or human"
    bool needs_ops
  }
  events {
    int id PK
    string conversation_id
    float at
    string kind "customer, agent, ops, tms_ok, ..."
    json data
  }
  writes {
    string key PK "idempotency key"
    string tenant
    string ndr_id
    string action "unique with tenant and ndr_id"
    json payload
    string status "pending, done, rejected"
  }
  optouts {
    string who PK "hashed phone or shipment"
    float at
  }
  brands {
    string name PK
    json settings "tone, actions, languages, support"
  }
  locks {
    string name PK
    string owner
    float until "lease, so a crash frees it"
  }
  rates {
    string name PK "hash of the TMS key"
    json stamps "last minute of requests"
    int version "compare-and-swap"
  }
```
`events` is append-only. It is both the chat history and the audit trail.

## Trade-offs
| Choice | Gained | Given up |
|---|---|---|
| Rules first, LLM only when unsure | Free, instant, private, testable | Unusual phrasing needs the LLM or a person |
| LLM classifies and never writes | Cannot promise a refund or act on a prompt injection | Replies are fixed text and less chatty |
| A "yes" is needed before every write | Misunderstandings are caught before a courier moves | One more message |
| One write per NDR and action | No double booking | Moving a booked slot needs a person, because the TMS adds a second booking |
| Read the shipment before a first booking | Safe even if our database is lost | One more TMS request |
| Locks and rate limit in Postgres | Correct with many copies, no extra service | Slower than Redis; fine at 30 requests a minute |
| Vercel functions | No server to run | Reminders, retries and polling run every 15 minutes |
| TMS calls stop after about 25 seconds | The customer is not left waiting | Some writes finish in the background |
| Brand settings read on every message | A change applies to chats already open | One more database read |
| Plain JavaScript UI that polls | No build step | Updates arrive in 3 to 5 seconds, not instantly |

## Privacy and safety
- Names, phones, addresses and pincodes are masked before any LLM call and kept out of logs. The database holds them because the desk needs them.
- STOP is matched by rules before the LLM. It also blocks ops from messaging. Pilot customers are suppressed by hashed phone, test conversations per shipment, because every generated sandbox NDR has the same phone.
- Eval conversations store the caller's TMS key so they survive a restart. They are left out of the metrics.
