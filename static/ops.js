// Ops console. No framework: state lives in the few variables below, and
// refresh() redraws whatever changed every five seconds.
const $ = (id) => document.getElementById(id);
const REASON = { CUSTOMER_NOT_REACHABLE: "Not reachable", ADDRESS_ISSUE: "Address issue", FUTURE_DELIVERY_REQUESTED: "Wants it later", CUSTOMER_REFUSED: "Refused", COD_NOT_READY: "Cash not ready" };
const LANGUAGE = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
const OUTCOME = { reattempt: "Re-attempt booked", address_update: "Address updated", prepaid: "Switched to prepaid", rto: "Returning to seller", opt_out: "Opted out", abuse: "Closed politely", handoff: "Handed to ops", no_reply: "No reply" };
const ACTION = { reattempt: "Re-attempt", address_update: "New address", prepaid: "Prepaid switch", rto: "Return", opt_out: "Opt-out" };
const BRANDS = ["Bewakoof", "boAt", "Bombay Shaving Co", "Lenskart Lite", "Mamaearth", "Plum", "Snitch", "Sugar Cosmetics", "The Souled Store", "Wakefit"];
const RESCUED = ["reattempt", "address_update", "prepaid"];

let view = "", offset = 0, current = null, shown = null, drawn = "", sideTab = "facts", page = "inbox";

// ---- helpers ----
function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in e ? (e[k] = v) : e.setAttribute(k, v);
  e.append(...children.filter((c) => c != null));   // text is appended as text, never as HTML
  return e;
}
const option = (value, text) => el("option", { value, textContent: text });
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const today = (t) => new Date(t * 1000).toDateString() === new Date().toDateString();
const when = (t) => today(t) ? clock(t) : new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
const niceDate = (iso) => new Date(iso + "T00:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });

async function api(path, body) {
  const r = await fetch("/api/ops/" + path, body && { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (r.status === 401) location.href = "/login";
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw Error(typeof d.detail === "string" ? d.detail : "That did not work. Please try again.");
  }
  return r.json();
}

function statusTag(c) {
  const [cls, text] = c.needs_ops ? ["warn", "Needs ops"] : c.mode === "human" ? ["info", "You are replying"]
    : c.outcome ? [RESCUED.includes(c.outcome) ? "ok" : c.outcome === "rto" ? "bad" : "", OUTCOME[c.outcome]]
    : c.stage === "confirm" ? ["info", "Awaiting yes"] : ["", c.replied ? "Talking" : "Waiting"];
  return el("span", { className: "tag " + cls, textContent: text });
}

// ---- list ----
async function drawList() {
  const p = new URLSearchParams({ offset, status: $("outcome").value || view });
  for (const f of ["q", "channel", "reason", "language", "brand"]) if ($(f).value) p.set(f, $(f).value);
  const d = await api("conversations?" + p);
  $("rows").replaceChildren(...d.items.map((c) => el("button",
    { className: "row" + (c.last?.from === "customer" ? " unread" : ""), "aria-current": c.id === current, onclick: () => open(c.id) },
    el("div", {}, el("strong", { textContent: c.name }), el("time", { textContent: when(c.updated_at) })),
    el("p", { textContent: c.last ? (c.last.from === "customer" ? "" : c.last.from === "ops" ? "Ops: " : "Agent: ") + c.last.text : "Not contacted" }),
    el("div", {}, el("small", { textContent: `${c.brand}, ${REASON[c.reason] || c.reason}` }), statusTag(c)))));
  for (const { brand } of d.items) if (![...$("brand").options].some((o) => o.value === brand)) $("brand").append(option(brand, brand));
  if (!d.items.length) $("rows").append(el("p", { className: "empty", textContent: "Nothing matches these filters." }));
  $("count").textContent = d.total ? `${offset + 1} to ${offset + d.items.length} of ${d.total}` : "";
  $("prev").disabled = !offset;
  $("next").disabled = offset + 50 >= d.total;
  if (!current && d.items.length && innerWidth > 760) await open(d.items[0].id);
}

async function open(id) {
  current = id; drawn = "";
  $("inbox").classList.add("reading");
  for (const r of $("rows").children) r.removeAttribute("aria-current");
  await Promise.all([drawTalk(), drawList()]);
}

// ---- conversation ----
function journey(c) {
  const has = (...kinds) => c.events.some((e) => kinds.includes(e.kind));
  const saved = has("tms_ok"), agreed = saved || has("tms_failed", "tms_blocked");
  const steps = [["Delivery failed", true], ["Contacted", has("agent", "ops")], ["Replied", c.replied], ["Agreed", agreed], ["Saved in TMS", saved]];
  const stuckAt = c.needs_ops ? steps.findIndex(([, done]) => !done) : -1;
  return el("ol", { className: "journey" }, ...steps.map(([text, done], i) => el("li", { className: done ? "done" : i === stuckAt ? "stuck" : "", textContent: text })));
}

const NOTES = {
  ndr: (d) => `Attempt ${d.attempt || 1} failed: ${d.remark || REASON[d.reason] || d.reason}`,
  pincode_check: (d) => `Pincode ${d.pincode} ${d.serviceable ? "is serviceable" : "is not serviceable"}`,
  tms_ok: (d) => `${ACTION[d.action]} saved in TMS${d.payload.date ? `: ${niceDate(d.payload.date)}, ${d.payload.slot}` : ""}${{ ops: ", by ops", retry: ", on retry", "already in TMS": ", it was already there" }[d.by] || ""}`,
  tms_failed: (d) => `${ACTION[d.action]} not confirmed by the TMS (${d.why})${d.will_retry ? ". Retrying safely" : ""}`,
  tms_blocked: (d) => `${ACTION[d.action]} blocked: ${d.why}`,
  outcome: (d) => OUTCOME[d.outcome] || d.outcome,
  takeover: () => "Ops took over", release: () => "Handed back to the agent", ops_resolved: () => "Closed by ops",
  llm: () => "Read by the AI model, personal details masked", skipped: (d) => `Not contacted: ${d.why}`,
};
function line(e) {
  if (["customer", "agent", "ops"].includes(e.kind)) {
    const who = { customer: "Customer", agent: e.data.reminder ? "Agent, reminder" : "Agent", ops: "Ops desk" }[e.kind];
    return el("div", { className: "msg " + e.kind }, e.data.text, el("small", { textContent: `${who}, ${clock(e.at)}` }));
  }
  const cls = e.kind === "tms_ok" ? " ok" : /failed|blocked/.test(e.kind) ? " bad" : "";
  return el("p", { className: "note" + cls, textContent: `${(NOTES[e.kind] || (() => e.kind))(e.data)}, ${clock(e.at)}` });
}

async function drawTalk() {
  if (!current) return $("talk").replaceChildren(el("p", { className: "empty", textContent: "Pick a conversation to see what happened and step in if needed." }));
  const id = current, c = await api("conversations/" + id);
  const state = [id, c.mode, c.needs_ops, c.stage, c.events.length].join();
  if (id !== current || state === drawn) return;   // nothing new: keep scroll position and typed text
  const typed = $("say")?.value || "", newChat = !drawn.startsWith(id);
  drawn = state; shown = c;
  const human = c.mode === "human", optedOut = c.outcome === "opt_out";
  const log = el("div", { className: "log" }, ...c.events.map(line));
  const reply = el("form", { className: "reply" });
  if (optedOut) reply.append(el("p", { textContent: "This customer opted out, so nobody can message them." }));
  else if (human) {
    reply.append(el("input", { className: "field", id: "say", value: typed, required: true, maxLength: 2000, placeholder: "Write to the customer", "aria-label": "Write to the customer", autocomplete: "off" }), el("button", { className: "btn main", textContent: "Send" }));
    reply.onsubmit = async (e) => { e.preventDefault(); const text = $("say").value; $("say").value = ""; if (!(await act("messages", { text }))) $("say").value = text; };
  } else reply.append(el("p", { textContent: c.needs_ops ? "The agent has stopped here. Take over to write to the customer." : c.stage === "closed" ? "The agent has finished. Take over to write to the customer." : "The agent is replying. Take over to write to the customer yourself." }));
  $("talk").replaceChildren(
    el("div", { className: "head" },
      el("div", {}, el("button", { className: "btn back", textContent: "Back", onclick: () => $("inbox").classList.remove("reading") }),
        el("div", {}, el("h2", { textContent: c.ndr.customer.name }), el("p", { textContent: `${c.awb}, ${LANGUAGE[c.language]}` })),
        el("span", { className: "grow" }), statusTag(c),
        optedOut ? null : el("button", { className: "btn" + (human ? "" : " main"), textContent: human ? "Hand back to agent" : "Take over", onclick: () => act("takeover", { human: !human }) })),
      journey(c)),
    log, reply);
  log.scrollTop = 1e9;
  if (newChat || sideTab === "facts") drawSide();   // leave an open phone alone, it updates itself
}

// ---- shipment pane ----
// c.ndr is the failed delivery as first reported and never changes. What is true
// now is that record plus every change the TMS has accepted since.
function shipmentNow(c) {
  const a = c.ndr.address, now = { address: [a.line1, a.city, a.pincode].filter(Boolean).join(", "), status: "Delivery failed", next: "Not booked", pay: `Cash, ₹${c.ndr.cod_amount}`, changed: {} };
  const first = { address: now.address, pay: now.pay };
  for (const { data: d } of c.events.filter((e) => e.kind === "tms_ok")) {
    if (d.action === "reattempt") [now.status, now.next, now.changed.next] = ["Re-attempt booked", `${niceDate(d.payload.date)}, ${d.payload.slot}`, true];
    if (d.action === "address_update") [now.address, now.changed.address] = [[d.payload.line1, d.payload.landmark, a.city, d.payload.pincode].filter(Boolean).join(", "), first.address];
    if (d.action === "prepaid") [now.pay, now.changed.pay] = ["Prepaid, payment link sent", first.pay];
    if (d.action === "rto") [now.status, now.next, now.changed.next] = ["Returning to seller", "Cancelled", true];
  }
  return now;
}
function drawSide() {
  const c = shown;
  const tab = (key, text) => el("button", { textContent: text, "aria-pressed": sideTab === key, onclick: () => { sideTab = key; drawSide(); } });
  const tabs = el("div", { className: "tabs" }, tab("facts", "Shipment"), tab("phone", "Customer's phone"));
  if (sideTab === "phone") return $("side").replaceChildren(tabs, el("iframe", { className: "phone", src: "/c/" + c.id, title: "What the customer sees" }));
  const now = shipmentNow(c), was = now.changed;
  const fact = (k, v, change) => el("div", { className: change ? "changed" : "" }, el("dt", { textContent: k }), el("dd", { textContent: v }), typeof change === "string" ? el("small", { textContent: "Was: " + change }) : null);
  const facts = el("div", { className: "facts" }, el("dl", {},
    fact("Status", now.status, was.next), fact("Next attempt", now.next, was.next), fact("Address", now.address || "Not given", was.address), fact("Payment", now.pay, was.pay),
    fact("Brand", c.brand), fact("Item", (c.ndr.items || []).map((i) => i.name).join(", ") || "Not given"), fact("Why it failed", c.ndr.courier_remark || REASON[c.reason] || c.reason), fact("Phone", c.ndr.customer.phone || "Not given")));
  if (c.outcome !== "opt_out" && (c.mode === "human" || c.needs_ops)) {
    const date = el("input", { type: "date", className: "field", id: "date", required: true, "aria-label": "Date" });
    const slot = el("select", { className: "field", "aria-label": "Slot" }, option("morning", "Morning"), option("afternoon", "Afternoon"), option("evening", "Evening"));
    const book = el("form", {}, date, slot, el("button", { className: "btn main", textContent: "Book re-attempt" }));
    book.onsubmit = (e) => { e.preventDefault(); act("action", { action: "reattempt", date: date.value, slot: slot.value }); };
    facts.append(el("div", { className: "acts" }, el("h3", { textContent: "Resolve it yourself" }), el("p", { textContent: "Saves to the TMS and tells the customer. Today to 3 days ahead, no Sundays." }), book,
      el("button", { className: "btn", textContent: "Switch to prepaid", onclick: () => act("action", { action: "prepaid" }) }),
      el("button", { className: "btn", textContent: "Return to seller", onclick: async () => (await ask("rto-dialog")) && act("action", { action: "rto" }) }),
      el("button", { className: "btn", textContent: "Mark as handled", onclick: () => act("action", { action: "resolve" }) }),
      el("p", { className: "error", id: "act-error", role: "alert" })));
  } else if (c.outcome !== "opt_out") facts.append(el("div", { className: "acts" }, el("p", { textContent: "Take over the conversation to book, return or switch payment yourself." })));
  $("side").replaceChildren(tabs, facts);
}

async function act(path, body) {
  try { await api(`conversations/${current}/${path}`, body); await refresh(); return true; }
  catch (e) {
    if (sideTab !== "facts") { sideTab = "facts"; drawn = ""; }
    await refresh();
    if ($("act-error")) $("act-error").textContent = e.message;
    return false;
  }
}
function ask(id) {
  const d = $(id);
  d.returnValue = ""; d.showModal();
  return new Promise((done) => (d.onclose = () => done(d.returnValue === "go")));
}

// ---- results ----
function drawResults(m) {
  const mins = m.median_minutes_to_resolve, share = (a, b) => (b ? (100 * a) / b : 0);
  const row = (...cells) => el("tr", {}, ...cells.map((c, i) => el("td", { className: i ? "n" : "" }, c)));
  const table = (head, rows) => el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { textContent: h })))), el("tbody", {}, ...rows));
  const bar = (pct) => { const i = el("i"); i.style.width = pct + "%"; return el("div", { className: "meter" }, i); };
  const headline = m.contacted ? el("h2", {}, el("em", { textContent: `${m.rescued} of ${m.contacted}` }), " failed deliveries now have a fix saved in the TMS.") : el("h2", { textContent: "No customers contacted yet." });
  $("results").replaceChildren(headline,
    el("div", { className: "funnel" }, ...[["Contacted", m.contacted], ["Replied", m.replied], ["Resolved", m.resolved], ["Rescued", m.rescued]].map(([k, v]) => el("div", {}, el("b", { textContent: v }), k))),
    el("section", {}, el("h3", { textContent: "Against the pilot goals" }), table(["Measure", "Now", "Goal"], [
      row("Median time to resolve", mins == null ? "No data" : mins < 60 ? `${mins} min` : `${(mins / 60).toFixed(1)} h`, "Under 2 h"),
      row("Cost per rescue (AI and message fees)", m.inr_per_rescue == null ? "No data" : "₹" + m.inr_per_rescue.toFixed(2), "Under ₹10"),
      row("Rescued, of those contacted", m.rescued_pct == null ? "No data" : m.rescued_pct + "%", "Not set"),
      row("Waiting for the ops desk", m.needs_ops, "As few as possible")]),
      el("p", { className: "small", textContent: "Rescued means the TMS accepted a new slot, address or payment switch. RTO rate and re-attempt success need delivery results from the TMS." })),
    el("div", { className: "two" },
      el("section", {}, el("h3", { textContent: "Rescued by reason" }), table(["Reason", "", "Rescued"], Object.entries(m.by_reason).sort((a, b) => b[1][0] - a[1][0]).map(([k, [n, saved]]) => row(REASON[k] || k, bar(share(saved, n)), `${saved} of ${n}`)))),
      el("section", {}, el("h3", { textContent: "How conversations ended" }), table(["Outcome", "", "Count"], Object.entries(m.outcomes).sort((a, b) => b[1] - a[1]).map(([k, n]) => row(OUTCOME[k] || "Still open", bar(share(n, m.contacted)), n))))));
}

// ---- wiring ----
async function refresh() {
  await Promise.allSettled([
    api("metrics").then((m) => { $("ops-count").textContent = m.needs_ops || ""; if (page === "results") drawResults(m); }),
    ...(page === "inbox" ? [drawList(), drawTalk()] : []),
  ]);
}
for (const [k, v] of Object.entries(REASON)) { $("reason").append(option(k, v)); $("new-reason").append(option(k, v)); }
for (const [k, v] of Object.entries(LANGUAGE)) $("language").append(option(k, v));
for (const [k, v] of Object.entries(OUTCOME)) $("outcome").append(option(k, v));
for (const b of BRANDS) $("brand").append(option(b, b));

for (const f of ["q", "channel", "reason", "language", "brand", "outcome"]) $(f).oninput = () => { offset = 0; if (f === "channel") { current = null; drawn = ""; } drawList(); };
for (const b of $("views").children) b.onclick = () => {
  view = b.dataset.status; offset = 0; $("outcome").value = "";
  for (const x of $("views").children) x.setAttribute("aria-pressed", x === b);
  drawList();
};
for (const b of document.querySelectorAll("[data-page]")) b.onclick = () => {
  page = b.dataset.page;
  for (const x of document.querySelectorAll("[data-page]")) x === b ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current");
  $("inbox").hidden = page !== "inbox"; $("results").hidden = page !== "results";
  refresh();
};
$("prev").onclick = () => { offset = Math.max(0, offset - 50); drawList(); };
$("next").onclick = () => { offset += 50; drawList(); };
$("logout").onclick = async () => { await fetch("/api/logout", { method: "POST" }); location.href = "/login"; };
$("new").onclick = async () => {
  if (!(await ask("new-dialog"))) return;
  $("new").disabled = true; $("new").textContent = "Creating…";
  try {
    const { id } = await api("sandbox", { reason: $("new-reason").value, language: $("new-language").value });
    $("new-form").querySelector(".error").textContent = "";
    $("channel").value = "eval"; $("outcome").value = ""; $("views").children[0].click();
    if (page !== "inbox") document.querySelector("[data-page=inbox]").click();
    sideTab = "phone";
    await open(id);
  } catch (e) { $("new-form").querySelector(".error").textContent = e.message; $("new-dialog").showModal(); }
  $("new").disabled = false; $("new").textContent = "New test shipment";
};
drawTalk(); refresh();
setInterval(() => document.hidden || refresh(), 5000);
