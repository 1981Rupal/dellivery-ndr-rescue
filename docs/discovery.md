# Discovery note: Dellivery NDR rescue pilot

## Users
| Who | Needs |
|---|---|
| Customer | Fix the delivery in one short chat, in their own language |
| NDR desk (40 people, lead: Fatima) | See every conversation, take over, handle only what needs a person |
| Head of last-mile ops (Ritu) | Rescue numbers, and cost per rescue under ₹10 |
| TMS team (Karan) | No double bookings, no overload |
| Brands and Legal | No promises, no PII in third-party AI logs, STOP honoured |

## Today's process
A courier fails a delivery and the TMS records an NDR. The desk calls customers from a spreadsheet and reaches about 35%, usually after the parcel is already marked for return. Each RTO costs the brand ₹150 to ₹200.

The 2,000 sample events: not reachable 38%, address issue 23%, future delivery 14%, refused 13%, cash not ready 12%. Preferred language is missing for 31%, so we start from the city and switch to whatever the customer writes.

## Success metrics
| Metric | Baseline | Target (4 weeks) | Measured from |
|---|---|---|---|
| RTO rate, pilot brands | 31% | below 24% | TMS final status, against a hold-out group |
| Re-attempt success | not given | above 70% | TMS: delivered / re-attempts booked |
| Median time to resolve | not given | under 2 hours | NDR contacted to outcome saved |
| Contacted within 30 min | not measured | all, up to the pilot cap | NDR time to first message |
| Cost per rescue | not measured (the app estimates it) | under ₹10 | LLM and message fees / rescued |
| Double bookings, messages after STOP | n/a | zero | Audit timeline |

"Rescued" in the console means the TMS accepted a fix. It is a leading indicator: the parcel still has to be delivered.

## Scope
**In:** polling and webhook intake, chat in English, Hinglish, Hindi and Tamil, new slot, address fix with pincode check, prepaid switch, RTO confirmation, one reminder, one call on the chat page, STOP, ops console with takeover, per-brand settings.

**Out, and why:** real WhatsApp Business (approval takes longer than the pilot build); calls over a phone line (needs a provider account); courier app changes; refunds and discounts (brands' decision); changing a slot already booked (a person decides, because couriers are penalised).

## Conflicts and assumptions to confirm
1. **18% vs 31%.** 18% of COD orders fail first time, but RTO on pilot brands is 31%. These need the same denominator before we report anything.
2. **"If they insist, mark RTO."** We take one read-back and one "yes" as insisting.
3. **30 requests a minute** is shared by polling and live chats. A full scan of 2,000 NDRs is 40 pages, so polling is paced and chats go first.
4. **An address fix does not book a slot.** We save the address; the customer may then ask for a slot.
5. **Same-day cut-offs** (10:00, 14:00, 18:00) are our guess. Couriers must confirm.
6. **30-minute contact.** Polling runs every 15 minutes: enough for a new NDR, not for a long backlog, so we need the webhook too. The pilot stops at a contact cap; customers beyond it stay with the desk.
7. **Night messages.** Nobody mentioned quiet hours. 30-minute contact may conflict with them.
8. **STOP: per customer or per shipment?** Legal said "never message them again", but the TMS opt-out is per shipment. The pilot blocks by phone; Karan should confirm the TMS will too.

## What the sandbox showed (probed 26 Dec)
- A repeated Idempotency-Key replays the first answer, even with a different body. **A new key books again**, and the timeline shows two re-attempts. So one NDR must only ever produce one key.
- The TMS accepts conflicting writes, such as a re-attempt after an RTO. The agent has to refuse them itself.
- The NDR feed has no opt-out flag. Opt-outs made elsewhere are invisible unless each shipment is read. We would ask Karan to add one.
- Generated test NDRs all share one phone number, so test opt-outs are kept per shipment.

## Risks
| Risk | Response |
|---|---|
| Double booking after a lost TMS response | Same idempotency key on each retry, plus one write per NDR and action enforced by our database |
| Our database is lost, or ops booked outside the agent | Before a first booking or return, read the shipment: the same booking counts as done, a different one goes to ops |
| Wrong slot understood ("kal" is yesterday or tomorrow; "not tomorrow") | A day they rule out is not offered again ("away until Tuesday" rules out every day up to it); the date is read back and nothing is written without a "yes" |
| Model invents a promise | The model only classifies; every customer sentence is fixed text |
| PII reaches the LLM | Rules run first; the fallback gets a masked message only |
| TMS down for long | Customer is told a person will follow up, never "done"; the write is retried |
| Unusual phrasing beyond the samples | Confirm step, then hand to ops after three misunderstandings |
