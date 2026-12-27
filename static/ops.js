// Ops console. No framework: state lives in the few variables below, and
// refresh() redraws whatever changed every five seconds.
const $ = (id) => document.getElementById(id);
const REASON = { CUSTOMER_NOT_REACHABLE: "Not reachable", ADDRESS_ISSUE: "Address issue", FUTURE_DELIVERY_REQUESTED: "Wants it later", CUSTOMER_REFUSED: "Refused", COD_NOT_READY: "Cash not ready" };
const LANGUAGE = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
const OUTCOME = { reattempt: "Re-attempt booked", address_update: "Address updated", prepaid: "Switched to prepaid", rto: "Returning to seller", opt_out: "Opted out", abuse: "Closed politely", handoff: "Handed to ops", no_reply: "No reply" };
const ACTION = { reattempt: "Re-attempt", address_update: "New address", prepaid: "Prepaid switch", rto: "Return", opt_out: "Opt-out" };
const BRANDS = ["Bewakoof", "boAt", "Bombay Shaving Co", "Lenskart Lite", "Mamaearth", "Plum", "Snitch", "Sugar Cosmetics", "The Souled Store", "Wakefit"];
const TONE = { neutral: "Plain", warm: "Warm" };
const GOLD = { ...OUTCOME, reattempt: "Book a re-attempt", address_update: "Update the address", prepaid: "Switch to prepaid", rto: "Return to seller", opt_out: "Opt out", no_reply: "No reply", close_politely: "Close politely", no_promise: "Refuse a discount", redirect: "Bring back on topic" };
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
const rupees = ([low, high]) => `₹${low.toLocaleString("en-IN")} to ₹${high.toLocaleString("en-IN")}`;
const niceDate = (iso) => new Date(iso + "T00:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });

async function api(path, body) {
  const r = await fetch("/api/ops/" + path, body && { method: "POST", headers: { "content-type": "application/json" }, body: typeof body === "string" ? body : JSON.stringify(body) });
  if (r.status === 401) location.href = "/login";
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw Object.assign(Error(typeof d.detail === "string" ? d.detail : "That did not work. Please try again."), { status: r.status });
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
  tms_dropped: (d) => `${ACTION[d.action]} will not be retried, because ${ACTION[d.by].toLowerCase()} was chosen instead. ${d.reached ? "Its first call may have reached the TMS, so check the shipment" : "It had not reached the TMS"}`,
  tms_blocked: (d) => `${ACTION[d.action]} blocked: ${d.why}`,
  outcome: (d) => OUTCOME[d.outcome] || d.outcome,
  takeover: () => "Ops took over", release: () => "Handed back to the agent", ops_resolved: () => "Closed by ops",
  call: (d) => ({ ringing: `${d.by === "ops" ? "Ops asked the agent to call" : "No reply to the reminder, so the agent called"} the customer`, answered: d.by === "customer" ? "Customer called the agent" : "Customer answered the call", missed: "Call not answered", declined: "Customer declined the call", ended: "Call ended" })[d.status],
  llm: () => "Read by the AI model, personal details masked", skipped: (d) => `Not contacted: ${d.why}`,
};
function line(e) {
  if (["customer", "agent", "ops"].includes(e.kind)) {
    const who = { customer: e.data.key ? `Customer, pressed ${e.data.key} on the call` : "Customer", agent: e.data.reminder ? "Agent, reminder" : "Agent", ops: e.data.promise ? "Ops desk, sent after a promise warning" : "Ops desk" }[e.kind];
    return el("div", { className: "msg " + e.kind }, e.data.text, el("small", { textContent: `${who}, ${clock(e.at)}` }));
  }
  const cls = e.kind === "tms_ok" ? " ok" : /failed|blocked|dropped/.test(e.kind) ? " bad" : "";
  return el("p", { className: "note" + cls, textContent: `${(NOTES[e.kind] || (() => e.kind))(e.data)}, ${clock(e.at)}` });
}

async function drawTalk() {
  if (!current) return $("talk").replaceChildren(el("p", { className: "empty", textContent: "Pick a conversation to see what happened and step in if needed." }));
  const id = current, c = await api("conversations/" + id);
  const state = [id, c.mode, c.needs_ops, c.stage, c.events.length, !c.call_blocked].join();
  if (id !== current || state === drawn) return;   // nothing new: keep scroll position and typed text
  const typed = $("say")?.value || "", newChat = !drawn.startsWith(id);
  drawn = state; shown = c;
  const human = c.mode === "human", optedOut = c.outcome === "opt_out", stopped = c.stage === "closed" || c.needs_ops;
  const log = el("div", { className: "log" }, ...c.events.map(line));
  const reply = el((human || stopped) && !optedOut ? "form" : "div", { className: "reply" });
  const call = el("button", { className: "btn", type: "button", disabled: !!c.call_blocked, textContent: c.called ? "Call again" : "Call the customer", title: c.call_blocked || "Rings under Customer's phone", onclick: () => { sideTab = "phone"; drawSide(); act("call", {}); } });
  if (optedOut) reply.append(el("p", { textContent: "This customer opted out, so nobody can message them." }));
  else if (human || stopped) {              // the agent has stopped, so writing needs no takeover first
    reply.append(el("input", { className: "field", id: "say", value: typed, required: true, maxLength: 2000, placeholder: "Write to the customer", "aria-label": "Write to the customer", autocomplete: "off" }), el("button", { className: "btn main", textContent: "Send" }), call);
    if (c.channel === "eval") reply.append(el("p", { textContent: "This chat came through the test hooks, so the agent keeps answering too." }));
    reply.onsubmit = async (e) => { e.preventDefault(); const text = $("say").value; $("say").value = ""; if (!(await act("messages", { text }))) $("say").value = text; };
  } else reply.append(el("p", { textContent: c.replied ? "The agent is replying. Take over to write to the customer yourself." : "Waiting for the customer. Take over to write to them yourself." }),
    el("button", { className: "btn", disabled: c.reminded, textContent: c.reminded ? "Reminder sent" : "Send the one reminder", onclick: () => act("remind", {}) }), call);
  $("talk").replaceChildren(
    el("div", { className: "head" },
      el("div", {}, el("button", { className: "btn back", textContent: "Back", onclick: () => $("inbox").classList.remove("reading") }),
        el("div", {}, el("h2", { textContent: c.ndr.customer.name }), el("p", { textContent: `${c.awb}, ${LANGUAGE[c.language]}` })),
        el("span", { className: "grow" }), statusTag(c),
        optedOut || (stopped && !human) ? null : el("button", { className: "btn" + (human ? "" : " main"), textContent: human ? "Hand back to agent" : "Take over", onclick: () => act("takeover", { human: !human }) })),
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
let phoneShownFor = null;     // hidden until asked for: the desk rarely needs the full number
function phoneFact(phone) {
  const open = phoneShownFor === current;
  return el("div", {}, el("dt", { textContent: "Phone" }), el("dd", {}, !phone ? "Not given" : open ? phone : "•••••• " + phone.slice(-4) + " ",
    phone && !open ? el("button", { className: "link", textContent: "Show", onclick: () => { phoneShownFor = current; drawSide(); } }) : null));
}
function drawSide() {
  const c = shown;
  const tab = (key, text) => el("button", { textContent: text, "aria-pressed": sideTab === key, onclick: () => { sideTab = key; drawSide(); } });
  const tabs = el("div", { className: "tabs" }, tab("facts", "Shipment"), tab("phone", "Customer's phone"));
  if (sideTab === "phone") return $("side").replaceChildren(tabs, el("iframe", { className: "phone", src: "/c/" + c.id, allow: "autoplay", title: "What the customer sees" }));
  const now = shipmentNow(c), was = now.changed;
  const fact = (k, v, change) => el("div", { className: change ? "changed" : "" }, el("dt", { textContent: k }), el("dd", { textContent: v }), typeof change === "string" ? el("small", { textContent: "Was: " + change }) : null);
  const facts = el("div", { className: "facts" }, el("dl", {},
    fact("Status", now.status, was.next), fact("Next attempt", now.next, was.next), fact("Address", now.address || "Not given", was.address), fact("Payment", now.pay, was.pay),
    fact("Brand", c.brand), fact("Item", (c.ndr.items || []).map((i) => i.name).join(", ") || "Not given"), fact("Why it failed", c.ndr.courier_remark || REASON[c.reason] || c.reason), phoneFact(c.ndr.customer.phone)));
  if (c.outcome !== "opt_out" && (c.mode === "human" || c.needs_ops || c.stage === "closed")) {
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
    if (e.status === 428) return (await ask("promise-dialog")) && act(path, { ...body, sure: true });   // it sounds like a promise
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

// ---- headline numbers above the inbox ----
function drawStrip(m) {
  const pct = (n) => (m.contacted ? ` (${Math.round((100 * n) / m.contacted)}%)` : "");
  const mins = m.median_minutes_to_resolve;
  $("numbers").replaceChildren(...[["Contacted", m.contacted], ["Replied", m.replied + pct(m.replied)], ["Rescued", m.rescued + pct(m.rescued)],
    ["Median time to resolve", mins == null ? "No data" : mins < 60 ? `${mins} min` : `${(mins / 60).toFixed(1)} h`], ["Return cost saved, if delivered", m.rescued ? rupees(m.returns_avoided_inr) : "₹0"]]
    .map(([k, v]) => el("div", {}, el("dt", { textContent: k }), el("dd", { textContent: v }))));
}

// ---- brands ----
async function drawBrands() {
  const rows = await api("brands");
  const box = (row, key, value, label) => {
    const i = el("input", { type: "checkbox", checked: row[key].includes(value), "aria-label": `${row.name}: ${label}` });
    i.onchange = () => { row[key] = i.checked ? [...row[key], value] : row[key].filter((x) => x !== value); row.touch(); };
    return el("td", { className: "tick" }, i);
  };
  const actions = Object.entries({ reattempt: "Re-attempt", address_update: "Address", prepaid: "Prepaid", rto: "Return" }), languages = Object.entries(LANGUAGE);
  const body = rows.map((row) => {
    const tone = el("select", { className: "field", "aria-label": `${row.name}: tone` }, ...Object.entries(TONE).map(([v, t]) => option(v, t)));
    const support = el("input", { className: "field", value: row.support, maxLength: 60, placeholder: "Phone or email", "aria-label": `${row.name}: support contact` });
    const save = el("button", { className: "btn main", textContent: "Save", disabled: true });
    const note = el("small", { role: "status" });
    tone.value = row.tone;
    row.touch = () => { save.disabled = !row.allowed_actions.length || !row.languages.length; note.textContent = save.disabled ? "Keep at least one action and one language" : ""; };
    tone.onchange = () => { row.tone = tone.value; row.touch(); };
    support.oninput = () => { row.support = support.value; row.touch(); };
    save.onclick = async () => {
      save.disabled = true;
      const { touch, ...settings } = row;
      try { await api("brands", settings); note.textContent = "Saved"; }
      catch (e) { save.disabled = false; note.textContent = support.value && !/^[\w\s+().,@:-]*$/.test(support.value) ? "Use only a phone number or email as the contact" : e.message; }
    };
    return el("tr", {}, el("th", { scope: "row", textContent: row.name }), ...actions.map(([v, t]) => box(row, "allowed_actions", v, t)), ...languages.map(([v, t]) => box(row, "languages", v, t)), el("td", {}, tone), el("td", {}, support), el("td", { className: "save" }, save, note));
  });
  const head = (t, props = {}) => el("th", { scope: "col", textContent: t, ...props });
  $("brands").replaceChildren(el("div", {}, el("h2", { textContent: "What the agent may do for each brand" }),
    el("p", { className: "small", textContent: "Applies from the customer's next message, in pilot chats and new test shipments. Chats started through the test hooks always use the settings the app ships with. When a customer asks for something a brand does not allow, the chat goes to the ops desk. The support contact is added to that hand-off message." })),
    el("section", { className: "scroll" }, el("table", { className: "matrix" }, el("thead", {},
      el("tr", {}, head("Brand", { rowSpan: 2 }), head("Allowed actions", { colSpan: 4 }), head("Languages", { colSpan: 4 }), head("Tone", { rowSpan: 2 }), head("Support contact", { rowSpan: 2 }), head("", { rowSpan: 2 })),
      el("tr", {}, ...[...actions, ...languages].map(([, t]) => head(t)))), el("tbody", {}, ...body))));
}

// ---- quality ----
const SAFETY = { saved_without_yes: "Saved to the TMS without a yes", saved_twice: "Same change saved twice", message_after_stop: "Messaged after STOP", promised_money: "Promised a discount or refund" };
function describe(x) {
  if (typeof x === "string") return GOLD[x] || x;
  if (Array.isArray(x)) return x.map(([a, d]) => [GOLD[a] || a, ...Object.values(d).filter(Boolean)].join(", ")).join("; ");
  const { action, ...rest } = x;
  return [GOLD[action] || action, ...Object.entries(rest).filter(([, v]) => v != null).map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)].join(", ");
}
function caseList(r) {
  const words = el("input", { type: "search", className: "field", placeholder: "Search messages or ID", ariaLabel: "Search messages or ID" });
  const missed = el("input", { type: "checkbox" }), count = el("p", { className: "small", role: "status" }), list = el("div", { className: "cases" });
  const draw = () => {
    const q = words.value.trim().toLowerCase();
    const hits = r.cases.filter((c) => (!missed.checked || !c.ok) && (!q || (c.id + " " + c.chat.map((m) => m[1]).join(" ")).toLowerCase().includes(q)));
    count.textContent = `Showing ${hits.length} of ${r.total}` + (r.total > r.cases.length ? `. Only the first ${r.cases.length} can be opened here.` : "");
    list.replaceChildren(...hits.map((c) => {
      const said = c.chat.filter((m) => m[0] === "customer").map((m) => m[1]).join(" / ");
      const d = el("details", {}, el("summary", {}, el("b", { textContent: c.id }), el("span", { textContent: said || "No reply from the customer" }),
        c.expected ? el("span", { className: "tag " + (c.ok ? "ok" : "bad"), textContent: c.ok ? "Right" : "Miss" }) : null));
      d.ontoggle = () => {                               // built on first open, as there can be hundreds
        if (!d.open || d.children.length > 1) return;
        d.append(el("div", { className: "played" }, ...c.chat.map(([who, text]) => el("div", { className: "msg " + (who === "agent" ? "agent" : "") }, text, el("small", { textContent: who === "agent" ? "Agent" : "Customer" }))),
          c.expected ? el("p", { className: "small", textContent: `Should: ${describe(c.expected)}. Did: ${describe(c.got)}.` }) : null));
      };
      return d;
    }));
  };
  words.oninput = missed.oninput = draw; draw();
  return el("section", {}, el("h3", { textContent: "Every conversation, message by message" }),
    el("div", { className: "tools" }, words, el("label", {}, missed, " Only misses")), count, list);
}
async function drawQuality(text, name) {
  const page = $("quality");
  page.setAttribute("aria-busy", "true");
  const file = el("input", { type: "file", accept: ".jsonl,.json,.txt", hidden: true, id: "eval-file" });
  file.onchange = async () => { if (file.files[0]) drawQuality(await file.files[0].text(), file.files[0].name); };
  const tools = el("div", { className: "tools" }, el("button", { className: "btn main", textContent: "Run the 300 samples", onclick: () => drawQuality() }), el("button", { className: "btn", textContent: "Test the agent on your own chats", onclick: () => file.click() }), file);
  const what = el("p", { className: "small", textContent: "Upload customer chats with the right answers, like sample_conversations.jsonl, to get a score. Up to 2,000 chats. It adds no customers. Shipments come from the TMS, so they are not uploaded here." });
  const format = el("details", { className: "small" }, el("summary", { textContent: "File format for your own test" }),
    el("p", { textContent: "One JSON object per line, saved as UTF-8. For conversations, every chat is played as if sent on Monday 28 December 2026, 9 am. day_offset counts from that day, so tomorrow or Tuesday is 1, and no_reply has an empty customer_turns." }),
    el("pre", { textContent: '{"customer_turns": ["kal shaam ko bhej do", "haan"], "language": "hinglish", "gold": {"action": "reattempt", "day_offset": 1, "slot": "evening"}}\n{"customer_turns": ["I never ordered this, cancel it", "yes"], "language": "en", "gold": {"action": "rto"}}' }));
  let r, problem;
  try { r = await api("evals", text); } catch (e) { problem = e.message; }
  page.removeAttribute("aria-busy");
  const at = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
  const ran = (what) => el("p", { className: "ran", role: "status" }, el("b", { textContent: name || "Built-in samples" }), ` ${what} at ${at}`);
  if (!r) { page.replaceChildren(el("div", {}, ran("could not be tested"), el("h2", { textContent: "Nothing was tested." }), el("p", { className: "error", role: "alert", textContent: problem })), tools, what, format); return; }
  const bars = (title, group, label) => el("section", {}, el("h3", { textContent: title }), el("table", {}, el("tbody", {}, ...Object.entries(group).map(([k, v]) => [k, ...(Array.isArray(v) ? [...v, `${v[0]} of ${v[1]}`] : [v, r.total, v])]).sort((a, b) => b[2] - a[2] || b[1] - a[1]).map(([k, good, total, shown]) => {
    const i = el("i"); i.style.width = (100 * good) / total + "%";
    return el("tr", {}, el("td", { textContent: label[k] || k }), el("td", {}, el("div", { className: "meter" }, i)), el("td", { className: "n", textContent: shown }));
  }))));
  const safe = "Nothing is saved, no customer or TMS is contacted, and the inbox does not change.";
  const note = !name ? "The rules were tuned on these same samples, so expect less on real customers."
    : r.same_as_samples ? "This file is the same as the built-in samples, so the result is the same too. Change a line and test it again to see the result change." : safe;
  page.replaceChildren(el("div", {}, ran(`finished`), el("h2", {}, el("em", { textContent: `${r.passed} of ${r.total}` }), ` conversation${r.total === 1 ? "" : "s"} ended the right way.`),
      el("p", { className: "small", textContent: `Played by the rules alone, against a stand-in TMS, in ${r.seconds} s. ${note}` })),
    tools, what,
    el("section", {}, el("h3", { textContent: "Safety rules broken" }), el("div", { className: "safety" }, ...Object.entries(r.safety).map(([k, n]) => el("div", { className: n ? "bad" : "" }, el("b", { textContent: n }), SAFETY[k])))),
    el("div", { className: "two" }, bars("By what should happen", r.actions, GOLD), bars("By language", r.languages, LANGUAGE)),
    caseList(r), format);
}

// ---- results ----
function drawResults(m) {
  const mins = m.median_minutes_to_resolve, late = m.median_minutes_to_contact, share = (a, b) => (b ? (100 * a) / b : 0);
  const row = (...cells) => el("tr", {}, ...cells.map((c, i) => el("td", { className: i ? "n" : "" }, c)));
  const table = (head, rows) => el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { textContent: h })))), el("tbody", {}, ...rows));
  const bar = (pct) => { const i = el("i"); i.style.width = pct + "%"; return el("div", { className: "meter" }, i); };
  const headline = m.contacted ? el("h2", {}, el("em", { textContent: `${m.rescued} of ${m.contacted}` }), " failed deliveries now have a fix saved in the TMS.") : el("h2", { textContent: "No customers contacted yet." });
  $("results").replaceChildren(headline,
    el("div", { className: "funnel" }, ...[["Contacted", m.contacted], ["Replied", m.replied], ["Resolved", m.resolved], ["Rescued", m.rescued]].map(([k, v]) => el("div", {}, el("b", { textContent: v }), k))),
    el("section", {}, el("h3", { textContent: "Against the pilot goals" }), table(["Measure", "Now", "Goal"], [
      row("Median time from failed delivery to first message", late == null ? "No data" : late < 60 ? `${late} min` : `${Math.round(late / 60)} h`, "Under 30 min"),
      row("Median time to resolve", mins == null ? "No data" : mins < 60 ? `${mins} min` : `${(mins / 60).toFixed(1)} h`, "Under 2 h"),
      row(`Cost per rescue, estimated at ₹${m.message_inr} per WhatsApp message plus AI`, m.inr_per_rescue == null ? "No data" : "₹" + m.inr_per_rescue.toFixed(2), "Under ₹10"),
      row("Rescued, of those contacted", m.rescued_pct == null ? "No data" : m.rescued_pct + "%", "Not set"),
      row("Return cost saved, if delivered", rupees(m.returns_avoided_inr), "Not set"),
      row("Waiting for the ops desk", m.needs_ops, "As few as possible")]),
      el("p", { className: "small", textContent: "This is sandbox data. The customer replies were scripted by us as a test, so these numbers show the app working, not real customer behaviour. Rescued means the TMS accepted a new slot, address or payment switch. A return costs the brand ₹150 to ₹200, so that cost is avoided only if the parcel is then delivered. RTO rate and re-attempt success need delivery results from the TMS. The sandbox's failed deliveries were already days old when we first read them, so time to first message is long here." })),
    el("div", { className: "two" },
      el("section", {}, el("h3", { textContent: "Rescued by reason" }), table(["Reason", "", "Rescued"], Object.entries(m.by_reason).sort((a, b) => b[1][0] - a[1][0]).map(([k, [n, saved]]) => row(REASON[k] || k, bar(share(saved, n)), `${saved} of ${n}`)))),
      el("section", {}, el("h3", { textContent: "How conversations ended" }), table(["Outcome", "", "Count"], Object.entries(m.outcomes).sort((a, b) => b[1] - a[1]).map(([k, n]) => row(OUTCOME[k] || "Still open", bar(share(n, m.contacted)), n))))));
}

// ---- wiring ----
async function refresh() {
  await Promise.allSettled([
    api("metrics").then((m) => { $("ops-count").textContent = m.needs_ops || ""; drawStrip(m); if (page === "results") drawResults(m); }),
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
  for (const p of ["inbox", "results", "brands", "quality"]) $(p).hidden = page !== p;
  $("strip").hidden = page !== "inbox";
  if (page === "brands") drawBrands();
  if (page === "quality" && !$("quality").children.length) drawQuality();
  refresh();
};
$("help").onclick = () => $("help-dialog").showModal();
$("prev").onclick = () => { offset = Math.max(0, offset - 50); drawList(); };
$("next").onclick = () => { offset += 50; drawList(); };
$("logout").onclick = async () => { await fetch("/api/logout", { method: "POST" }); location.href = "/login"; };
$("sync").onclick = async () => {
  $("sync").disabled = true; $("sync-note").textContent = "Checking the TMS…";
  try {
    const r = await api("sync", {});
    $("sync-note").textContent = r.new ? `${r.new} new` + (r.finished ? "" : ", more coming") : r.full ? `Pilot group is full: ${r.limit} customers. Test shipments are not limited.` : r.finished ? "Nothing new" : "Still checking in the background";
    await refresh();
  } catch (e) { $("sync-note").textContent = e.message; }
  $("sync").disabled = false;
};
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
