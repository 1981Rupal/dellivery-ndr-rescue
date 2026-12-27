// The incoming call on the customer's page. The server decides what is said and which keys exist;
// this file rings, reads it aloud and sends the key.
const CALL_WORDS = {
  en: { incoming: "Incoming call about your delivery", answer: "Answer", decline: "Decline", end: "End call", again: "Hear it again", wait: "One moment…", mute: "This device has no voice for this language, so please read the message." },
  hinglish: { incoming: "Aapki delivery ke baare mein call", answer: "Uthayein", decline: "Kaatein", end: "Call kaatein", again: "Dobara sunein", wait: "Ek minute…", mute: "Is device mein Hindi awaaz nahi hai, kripya message padh lein." },
  hi: { incoming: "आपकी डिलीवरी के बारे में कॉल", answer: "उठाएँ", decline: "काटें", end: "कॉल काटें", again: "दोबारा सुनें", wait: "एक मिनट…", mute: "इस डिवाइस में हिंदी आवाज़ नहीं है, कृपया संदेश पढ़ लें।" },
  ta: { incoming: "உங்கள் டெலிவரி பற்றிய அழைப்பு", answer: "எடுக்கவும்", decline: "நிராகரி", end: "அழைப்பை முடி", again: "மீண்டும் கேட்க", wait: "ஒரு நிமிடம்…", mute: "இந்தச் சாதனத்தில் தமிழ்க் குரல் இல்லை, செய்தியைப் படிக்கவும்." },
};

const SILENCE = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQAAAAA=";

function phoneCall({ url, language, brand, onChange }) {
  const box = document.getElementById("call"), speech = window.speechSynthesis;
  const player = new Audio();
  let shown = "", words = CALL_WORDS.en, busy = false, closed = 0, stopRing = () => {}, timers = [], talk = 0;

  const make = (tag, props = {}, ...children) => { const e = Object.assign(document.createElement(tag), props); e.append(...children); return e; };
  const later = (fn, ms) => timers.push(setTimeout(fn, ms));
  function quiet() { talk++; stopRing(); stopRing = () => {}; timers.forEach(clearTimeout); timers = []; speech?.cancel(); player.pause(); }

  async function tell(body) {
    if (busy) return;
    busy = true;
    try {
      const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      if (!r.ok) throw 0;
      busy = false; show(await r.json());
    } catch { busy = false; shown = ""; }       // the next refresh brings the true state back
    onChange();
  }

  // Two soft tones and a pause. A browser allows sound only after a first click on the page.
  function ring() {
    if (!navigator.userActivation?.hasBeenActive) return;
    const audio = new AudioContext(), volume = new GainNode(audio, { gain: 0 });
    for (const frequency of [425, 475]) { const tone = new OscillatorNode(audio, { frequency }); tone.connect(volume); tone.start(); }
    volume.connect(audio.destination);
    for (let t = 0; t < 45; t += 3) for (const at of [t, t + 0.6]) { volume.gain.setValueAtTime(0.05, audio.currentTime + at); volume.gain.setValueAtTime(0, audio.currentTime + at + 0.4); }
    stopRing = () => audio.close();
  }

  // A voice on the device first. One that works online only as a second choice.
  function voiceFor(lang) {
    const all = (speech?.getVoices() || []).filter((v) => v.lang.toLowerCase().startsWith(lang));
    const best = (v) => (v.localService ? 2 : 0) + (/in$/i.test(v.lang) ? 1 : 0);
    return all.sort((a, b) => best(b) - best(a))[0];
  }
  function play(files, done, fail) {
    const mine = ++talk, next = (i) => {
      if (mine !== talk) return;
      if (i === files.length) return done();
      player.onended = () => next(i + 1); player.onerror = () => mine === talk && fail();
      player.src = files[i]; player.play().catch((e) => mine === talk && e.name === "NotAllowedError" && fail());
    };
    box.querySelector(".mute").hidden = true;
    next(0);
  }
  function say(lines, lang, done) {
    speech?.cancel();
    const mine = ++talk, voice = voiceFor(lang), readable = Date.now() + 1500 + lines.join(" ").length * 60;   // time to read it, even if the voice fails
    const finish = () => { if (mine === talk) later(() => mine === talk && done(), Math.max(0, readable - Date.now())); };
    box.querySelector(".mute").hidden = !!voice;
    if (!voice) return finish();
    lines.forEach((text, i) => {
      const u = Object.assign(new SpeechSynthesisUtterance(text), { voice, lang: voice.lang, rate: 0.95 });
      if (i === lines.length - 1) u.onend = u.onerror = finish;
      speech.speak(u);
    });
  }

  const unlock = () => { speech?.speak(new SpeechSynthesisUtterance("")); player.src = SILENCE; player.play().catch(() => {}); };      // phones let a page speak only after a tap

  const round = (cls, text, onclick) => make("button", { className: "round " + cls, type: "button", onclick }, make("i", { ariaHidden: "true", innerHTML: '<svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor"><path d="M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.2.4 2.4.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1A17 17 0 0 1 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.2.2 2.4.6 3.6.1.3 0 .7-.2 1z"/></svg>' }), text);
  function who(text) { return make("div", { className: "who" }, make("div", { className: "face", textContent: "D", ariaHidden: "true" }), make("h2", { textContent: "Dellivery" }), make("p", { textContent: text })); }

  function show(call) {
    if (busy) return;
    if (!call || call.status === "ended") { if (shown) { quiet(); shown = ""; box.hidden = true; box.replaceChildren(); } return; }
    if (call.id === closed) return;
    const key = [call.id, call.status, call.step].join();
    if (key === shown) return;
    quiet(); shown = key; box.hidden = false;
    words = CALL_WORDS[language()] || CALL_WORDS.en;
    if (call.status === "ringing") {
      const start = () => { unlock(); tell({ status: "answered" }); };
      box.replaceChildren(who(words.incoming), make("div", { className: "rounds" }, round("no", words.decline, () => tell({ status: "declined" })), round("yes ringing", words.answer, start)));
      ring(); later(() => tell({ status: "missed" }), 45000);
      return;
    }
    const press = (k) => { if (busy) return; quiet(); box.querySelector(".said").textContent = words.wait; box.querySelector(".keys").replaceChildren(); tell({ key: k, step: call.step }); };
    const end = () => { closed = call.id; quiet(); tell({ status: "ended" }); shown = ""; box.hidden = true; };
    const last = !Object.keys(call.keys).length;
    const done = () => last && later(end, 1500), device = () => say(call.speak, call.voice, done);
    const read = () => (call.audio.length ? play(call.audio, done, device) : device());
    const button = (k, text, onclick) => make("button", { type: "button", onclick }, make("b", { textContent: k }), make("span", { textContent: text }));
    box.onkey = (k) => (k === "0" ? read() : call.keys[k] && press(k));
    box.replaceChildren(who(brand()), make("p", { className: "said", role: "status", textContent: call.text }), make("p", { className: "mute", hidden: true, textContent: words.mute }),
      make("div", { className: "keys" }, ...Object.entries(call.keys).map(([k, text]) => button(k, text, () => press(k))), button("0", words.again, read)),
      make("div", { className: "rounds" }, round("no", words.end, end)));
    read();
  }

  addEventListener("keydown", (e) => { if (!box.hidden && /^\d$/.test(e.key) && !e.repeat && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); box.onkey?.(e.key); } });
  addEventListener("pagehide", () => { if (shown.includes("answered")) navigator.sendBeacon(url, new Blob(['{"status":"ended"}'], { type: "application/json" })); });
  speech?.getVoices();                            // browsers load the list on the first ask
  show.dial = () => { unlock(); tell({ status: "dialled" }); };
  return show;
}
