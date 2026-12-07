// Awaaz frontend: vanilla JS, hash router, no build step, no dependencies.
const $app = document.getElementById("app");
let timer = null; // polling timer, cleared on every route change

// ------------------------------------------------------------------ identity
// No login screen. This device is the account; the id never leaves the device
// except as the X-Device header.
function deviceId() {
  let id = localStorage.getItem("awaaz_device");
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() : "d-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10)).replace(/[^A-Za-z0-9_-]/g, "");
    localStorage.setItem("awaaz_device", id);
  }
  return id;
}

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const li = (arr) => (arr && arr.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="soft">—</p>`);
const bar = (v, max) => `<span class="bar">${"█".repeat(Math.round((v / max) * 10))}${"░".repeat(10 - Math.round((v / max) * 10))}</span>`;
const fmtTime = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const go = (hash) => { location.hash = hash; };

// Never show raw provider JSON to the reader; always show something actionable.
function nice(m) {
  const s = String(m ?? "").trim();
  if (!s || s === "undefined" || s === "null") return "Something went wrong. Try again.";
  if (/^[[{]/.test(s)) return "The server returned an unexpected error. Try again.";
  return s.length > 240 ? s.slice(0, 240) + "…" : s;
}
const errBox = (msg, btn = "Try again") => `<div class="box"><p>${esc(nice(msg))}</p><button class="retry">${btn}</button></div>`;

async function api(path, { method = "GET", body, form } = {}) {
  const opts = { method, headers: { "X-Device": deviceId() } };
  if (form) opts.body = form;
  else if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(apiUrl("/api" + path), opts); }
  catch (e) {
    if (/No server address/.test(e.message)) throw e;   // config problem, not a network blip
    throw new Error("Cannot reach the server. Is it running / are you online?");
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail || msg; } catch {}
    const e = new Error(nice(msg)); e.status = res.status; throw e;
  }
  return res.json();
}

function fail(e) {
  $app.innerHTML = `<h1>Something went wrong</h1><p>${esc(nice(e.message))}</p><div class="row"><button class="primary" id="again">Try again</button><a class="btn" href="#/">Home</a></div>`;
  document.getElementById("again").onclick = () => route();
}

// Public ad flags. ads.js reads these; nothing secret is exposed.
(async () => {
  try {
    const h = await (await fetch(apiUrl("/api/health"))).json();
    window.AWAAZ_DEV_ADS = !!h.dev_ads;
    window.AWAAZ_ADMOB = { rewarded: h.admob_rewarded || "" };
  } catch { /* offline: ads.js falls back to granting the feature */ }
})();

// Ask for the opt-in unlock. Returns true when the action may proceed.
// A cancelled ad returns false; an ad that could not load still returns true —
// a broken ad network must never block someone's practice.
async function unlock(placement) {
  if (!window.AwaazAds) return true;
  if (!AwaazAds.canShow(placement)) return true;
  try {
    const r = await AwaazAds.showRewarded(placement);
    return !!(r && r.granted);
  } catch {
    return false;
  }
}

// ------------------------------------------------------------------ views

async function home() {
  const d = await api("/today");
  const date = new Date(d.day + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const state = (s) => s.speak_score != null ? "spoken" : s.think_score != null ? "thought" : s.read_at ? "read" : "unread";
  const score = (s) => s.speak_score != null ? s.speak_score : s.think_score;
  const slotName = { india: "India", world: "World", wildcard: "Wildcard" };
  let html = `<p class="label">${esc(date)}${d.streak ? ` · streak ${d.streak}` : ""}</p><h1>Today</h1>`;
  html += d.stories.map((s) => {
    const sc = score(s);
    return `<a class="item" href="#/story/${s.id}"><div class="top"><span class="m">${slotName[s.slot] || s.slot} · ${state(s)}</span>${sc != null ? `<span class="score">${sc}<span class="of">/100</span></span>` : ""}</div><span class="t">${esc(s.title)}</span></a>`;
  }).join("");
  if (d.building) html += `<p class="soft">Preparing stories… ${esc(d.progress)}<br>This takes 1–2 minutes the first time each day.</p>`;
  else if (d.error) html += `<div class="box"><p>${esc(d.error)}</p><button id="retry">Try again</button></div>`;
  else if (d.stories.length < 3) html += `<div class="row"><button id="retry">Fetch remaining stories</button></div>`;
  if (d.recall_due) html += `<h2>Recall</h2><a class="item" href="#/recall/${d.recall_due.id}"><span class="m">from: ${esc(d.recall_due.title)}</span><span class="t">${esc(d.recall_due.question)}</span></a>`;
  if (d.predictions_due.length) {
    html += `<h2>Check your predictions</h2>` + d.predictions_due.map((p) => `<div class="box"><p class="soft">${esc(p.title)}</p><p>“${esc(p.text)}”</p>
      <div class="row" data-pred="${p.id}"><button data-o="happened">Happened</button><button data-o="partly">Partly</button><button data-o="no">Didn’t</button></div></div>`).join("");
  }
  // A fourth story, offered only once today's three have all been opened.
  const allOpened = d.stories.length >= 3 && d.stories.every((s) => s.read_at);
  if (allOpened) html += `<h2>More</h2><div class="row"><button id="extra">Open another story from the archive</button></div><div id="extraerr"></div>`;
  if (d.ad_state && d.ad_state.ad_free_until) {
    html += `<p class="soft">Ad-free until ${esc(new Date(d.ad_state.ad_free_until).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }))}.</p>`;
  } else if (d.ad_state) {
    html += `<p class="soft">${d.ad_state.rewarded_today} of ${d.ad_state.rewarded_cap} watched today. <a href="#/adfree">About ads</a></p>`;
  }
  $app.innerHTML = html;
  const retry = document.getElementById("retry");
  if (retry) retry.onclick = () => home().catch(fail);
  $app.querySelectorAll("[data-pred] button").forEach((b) => b.onclick = async () => {
    await api(`/predictions/${b.parentElement.dataset.pred}/resolve`, { method: "POST", body: { outcome: b.dataset.o } });
    home().catch(fail);
  });
  const extra = document.getElementById("extra");
  if (extra) extra.onclick = async () => {
    extra.disabled = true; extra.textContent = "Opening…";
    try {
      if (!(await unlock("extra_story"))) { extra.disabled = false; extra.textContent = "Open another story from the archive"; return; }
      const a = await api("/archive");
      if (!a || !a.id) { extra.textContent = "No earlier stories yet"; return; }
      go(`#/story/${a.id}`);
    } catch (e) {
      extra.disabled = false; extra.textContent = "Open another story from the archive";
      const box = document.getElementById("extraerr");
      box.innerHTML = errBox(e.message);
      box.querySelector(".retry").onclick = () => extra.click();
    }
  };
  if (d.building) timer = setTimeout(() => home().catch(fail), 4000);
}

async function story(id) {
  const s = await api(`/stories/${id}`);
  const d = s.dossier;
  let h = `<p class="label">${esc(s.slot)} · ${esc(s.day)}</p><h1>${esc(s.title)}</h1>`;
  h += `<h2>What happened</h2>${li(d.what_happened)}<h2>Background</h2>${li(d.background)}`;
  if (d.timeline.length) h += `<h2>Timeline</h2><table>${d.timeline.map((t) => `<tr><td style="width:28%">${esc(t.when)}</td><td>${esc(t.event)}</td></tr>`).join("")}</table>`;
  if (d.key_numbers.length) h += `<h2>Key numbers</h2><table>${d.key_numbers.map((t) => `<tr><td>${esc(t.label)}</td><td class="n">${esc(t.value)}</td></tr>`).join("")}</table>`;
  if (d.outlet_framing.length) h += `<h2>How outlets framed it</h2>${li(d.outlet_framing.map((o) => `${o.source}: ${o.framing}`))}`;
  if (d.glossary.length) h += `<h2>Terms</h2>${li(d.glossary.map((g) => `${g.term} — ${g.meaning}`))}`;
  h += `<h2>Sources</h2><ul>${s.sources.map((x) => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.source)}</a> — ${esc(x.title)}</li>`).join("")}</ul>`;
  h += `<div class="row"><a class="btn primary" href="#/story/${id}/think">Now think →</a>${s.think_score != null ? `<a class="btn" href="#/story/${id}/speak">Speak</a>` : ""}${s.last_session ? `<a class="btn" href="#/session/${s.last_session}">Last result</a>` : ""}<a class="btn" href="#/">Back</a></div>`;
  h += `<div class="row"><button id="rapid">Rapid fire · 30 seconds</button></div><div id="rapiderr"></div>`;
  $app.innerHTML = h;
  document.getElementById("rapid").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "Opening…";
    try {
      if (!(await unlock("rapid_fire"))) { ev.target.disabled = false; ev.target.textContent = "Rapid fire · 30 seconds"; return; }
      const sess = await api(`/stories/${id}/sessions`, { method: "POST", body: { focus: "Rapid fire: one question, thirty seconds. No follow-up." } });
      location.replace(`#/speak/${sess.id}?q=${encodeURIComponent(sess.question)}&max=1&rapid=1&focus=${encodeURIComponent(sess.focus)}`);
    } catch (e) {
      ev.target.disabled = false; ev.target.textContent = "Rapid fire · 30 seconds";
      const box = document.getElementById("rapiderr");
      box.innerHTML = errBox(e.message);
      box.querySelector(".retry").onclick = () => document.getElementById("rapid").click();
    }
  };
  api(`/stories/${id}/read`, { method: "POST" }).catch(() => {});
}

const FIELDS = [
  ["affected", "What gets affected?", "Places, sectors, systems, infrastructure…"],
  ["stakeholders", "Who gains, who loses?", "Government, states, industry, ordinary people, other countries…"],
  ["worries", "What worries you?", "Risks, side effects, what could go wrong…"],
  ["upsides", "What could be good?", "Benefits, opportunities, who is helped…"],
  ["prediction", "Your prediction", "What happens next? Checked after 7 days."],
];

async function think(id) {
  const s = await api(`/stories/${id}`);
  const levels = {}; // field -> highest hint level used
  let h = `<p class="label">Think first</p><h1>${esc(s.title)}</h1><p class="soft">Write your own analysis before seeing anything. Short phrases are fine. Hints cost points.</p>`;
  h += FIELDS.map(([k, label, ph]) => `<div class="field" data-f="${k}"><div class="top"><strong>${label}</strong>${k === "prediction" ? "" : `<button data-hint="${k}">Hint</button>`}</div>
    <textarea id="f-${k}" placeholder="${esc(ph)}"></textarea><div id="h-${k}"></div></div>`).join("");
  h += `<div class="row"><button class="primary" id="submit">Check my thinking</button><a class="btn" href="#/story/${id}">Back to facts</a></div><div id="result"></div>`;
  $app.innerHTML = h;

  $app.querySelectorAll("[data-hint]").forEach((b) => b.onclick = async () => {
    const k = b.dataset.hint;
    const level = Math.min(4, (levels[k] || 0) + 1);
    b.disabled = true; b.textContent = "…";
    try {
      const r = await api(`/stories/${id}/hint`, { method: "POST", body: { field: k, level, current_text: document.getElementById(`f-${k}`).value } });
      levels[k] = level;
      const box = document.getElementById(`h-${k}`);
      box.innerHTML += `<div class="hint"><span class="label">hint ${level}/4</span><br>${r.reveal ? li(r.reveal) : esc(r.hint)}</div>`;
      b.textContent = level >= 4 ? "Revealed" : `Hint ${level + 1}`;
      b.disabled = level >= 4;
    } catch (e) {
      b.textContent = level > 1 ? `Hint ${level}` : "Hint"; b.disabled = false;
      const box = document.getElementById(`h-${k}`);
      box.insertAdjacentHTML("beforeend", errBox(e.message));
      box.querySelector(".retry").onclick = () => { box.querySelector(".retry").parentElement.remove(); b.click(); };
    }
  });

  document.getElementById("submit").onclick = async (ev) => {
    const answers = {}; FIELDS.forEach(([k]) => answers[k] = document.getElementById(`f-${k}`).value);
    ev.target.disabled = true; ev.target.textContent = "Checking…";
    try {
      const r = await api(`/stories/${id}/think`, { method: "POST", body: { answers, hints: levels } });
      const p = r.parts;
      document.getElementById("result").innerHTML = `<h2>Your thinking</h2><p class="big">${r.score}<span class="soft" style="font-size:1rem"> / 100</span></p>
        <p class="soft">${r.raw} raw − ${r.penalty} for ${r.hints_used} hint step(s)</p>
        <table><tr><td>Breadth</td><td class="n">${p.breadth}/25</td><td>${bar(p.breadth, 25)}</td></tr>
        <tr><td>Depth</td><td class="n">${p.depth}/25</td><td>${bar(p.depth, 25)}</td></tr>
        <tr><td>Balance</td><td class="n">${p.balance}/25</td><td>${bar(p.balance, 25)}</td></tr>
        <tr><td>Evidence</td><td class="n">${p.evidence}/25</td><td>${bar(p.evidence, 25)}</td></tr></table>
        ${r.strong_points.length ? `<h2>Done well</h2>${li(r.strong_points)}` : ""}
        <h2>What you didn’t consider</h2>${r.gaps.length ? `<ul>${r.gaps.map((g) => `<li><strong>${esc(g.area)}</strong> — ${esc(g.missing)}</li>`).join("")}</ul>` : li([])}
        <h2>Go one step further</h2><p>${esc(r.second_order_nudge)}</p><p>${esc(r.steelman_prompt)}</p>
        <div class="row"><a class="btn primary" href="#/story/${id}/speak">Speak about it →</a><a class="btn" href="#/">Home</a></div>`;
      ev.target.style.display = "none";
      document.getElementById("result").scrollIntoView();
    } catch (e) {
      ev.target.disabled = false; ev.target.textContent = "Check my thinking";
      const box = document.getElementById("result");
      box.innerHTML = errBox(e.message);
      box.querySelector(".retry").onclick = () => document.getElementById("submit").click();
    }
  };
}

// ---- speaking: record -> upload -> follow-up -> ... -> finish
async function speakNew(storyId, params) {
  const focus = params.get("focus") || "";
  const parent = params.get("parent") ? Number(params.get("parent")) : null;
  // A retry is an extra attempt, not a toll: the score is already on screen and
  // the reader chose to go again. This is the only place the `retry` ad lives.
  if (parent && !(await unlock("retry"))) { go(`#/session/${parent}`); return; }
  const s = await api(`/stories/${storyId}/sessions`, { method: "POST", body: { focus, parent_id: parent } });
  location.replace(`#/speak/${s.id}?q=${encodeURIComponent(s.question)}&max=${s.max_turns}&focus=${encodeURIComponent(s.focus || "")}`);
}

async function speak(sid, params) {
  let idx = 0;
  let question = params.get("q") || "";
  const max = Number(params.get("max") || 3);
  const focus = params.get("focus") || "";
  const rapid = params.get("rapid") === "1";
  const CAP = 30; // rapid-fire rounds stop themselves
  let stream, rec, chunks = [], t0 = 0, tick = null, cap = null, blob = null, ext = "webm";

  function ui(state, extra = "") {
    const head = `<p class="label">Question ${idx + 1} of ${max}</p>${focus ? `<div class="box"><span class="label">Focus this time</span><br>${esc(focus)}</div>` : ""}<p class="q">${esc(question)}</p>`;
    if (state === "idle") $app.innerHTML = head + (rapid
      ? `<p class="soft">Thirty seconds. One answer, no follow-up. Point, reason, example.</p>`
      : `<p class="soft">Aim for 90–120 seconds. Structure: point → reasons → example → conclusion.</p>`) + `<button class="primary recbtn" id="rec">● Start speaking</button>${extra}`;
    if (state === "recording") $app.innerHTML = head + `<p class="center"><span class="rec" id="clock">● ${rapid ? fmtTime(CAP) : "00:00"}</span></p><button class="primary recbtn" id="stop">■ Stop</button>`;
    if (state === "review") $app.innerHTML = head + `<p class="center soft">Recorded ${fmtTime((Date.now() - t0) / 1000)}.</p>${extra}<div class="row"><button class="primary" id="send">Send</button><button id="redo">Redo</button></div>`;
    if (state === "busy") $app.innerHTML = head + `<p class="center">${esc(extra)}</p>`;
    bind();
  }

  function bind() {
    const $ = (i) => document.getElementById(i);
    if ($("rec")) $("rec").onclick = start;
    if ($("stop")) $("stop").onclick = stop;
    if ($("redo")) $("redo").onclick = () => ui("idle");
    if ($("send")) $("send").onclick = send;
    if ($("next")) $("next").onclick = () => { question = $("next").dataset.q; idx += 1; ui("idle"); };
    if ($("finish")) $("finish").onclick = finish;
  }

  async function start() {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch { alert("Microphone blocked. Allow it in the browser/site settings. (HTTPS is required.)"); return; }
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"].find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || "";
    ext = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
    rec = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
    chunks = [];
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    rec.onstop = () => { blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" }); stream.getTracks().forEach((t) => t.stop()); };
    rec.start(1000);
    t0 = Date.now();
    ui("recording");
    tick = setInterval(() => {
      const c = document.getElementById("clock");
      if (!c) return;
      const secs = (Date.now() - t0) / 1000;
      c.textContent = rapid ? "● " + fmtTime(Math.max(0, CAP - secs)) : "● " + fmtTime(secs);
    }, 500);
    // Rapid-fire rounds stop themselves at thirty seconds; the recording is kept.
    if (rapid) cap = setTimeout(() => { if (rec && rec.state === "recording") stop(); }, CAP * 1000);
  }

  function stop() {
    clearInterval(tick); clearTimeout(cap);
    rec.stop();
    const secs = (Date.now() - t0) / 1000;
    setTimeout(() => ui("review", !rapid && secs < 15000 ? `<p class="soft center">That was short. Redo for a better score?</p>` : ""), 300);
  }

  async function send() {
    ui("busy", "Transcribing…");
    const form = new FormData();
    form.append("idx", idx); form.append("question", question); form.append("audio", blob, `turn${idx}.${ext}`);
    try {
      const r = await api(`/sessions/${sid}/turns`, { method: "POST", form });
      const m = r.metrics;
      const summary = `<div class="box"><span class="label">You said</span><p class="soft">${esc(r.transcript)}</p><p class="soft">${m.words} words · ${m.wpm} wpm · fillers ${m.filler_hard}+${m.filler_soft} · pauses ${m.pauses}</p></div>`;
      if (r.done) $app.innerHTML = `<p class="label">Done speaking</p>${summary}<div class="row"><button class="primary" id="finish">Get my score</button></div>`;
      else $app.innerHTML = `<p class="label">Follow-up</p>${summary}<p class="q">${esc(r.followup)}</p><div class="row"><button class="primary" id="next" data-q="${esc(r.followup)}">Answer follow-up</button><button id="finish">Skip, score me now</button></div>`;
      bind();
    } catch (e) {
      const msg = e.message === "too_short" ? "I couldn’t hear enough speech. Move closer to the mic and speak a little longer." : e.message;
      ui("review", errBox(msg, "Send again") + `<p class="soft center">Your recording is still here — nothing to re-record.</p>`);
      const rb = document.querySelector("#app .retry");
      if (rb) rb.onclick = () => send();
    }
  }

  async function finish() {
    $app.innerHTML = `<p class="center">Scoring… this takes a few seconds.</p>`;
    try { await api(`/sessions/${sid}/finish`, { method: "POST" }); go(`#/session/${sid}`); }
    catch (e) { fail(e); }
  }

  ui("idle");
}

const deliveryTable = (m) => `<table>
    <tr><td>Pace</td><td class="n">${m.wpm} wpm</td><td class="soft">ideal 120–160</td></tr>
    <tr><td>Words</td><td class="n">${m.words}</td><td class="soft">${Math.round(m.speaking_seconds)}s speaking</td></tr>
    <tr><td>Fillers</td><td class="n">${m.filler_hard} + ${m.filler_soft}</td><td class="soft">${esc(Object.entries(m.filler_detail).map(([k, v]) => `${k}×${v}`).join(" "))}</td></tr>
    <tr><td>Pauses ≥0.8s</td><td class="n">${m.pauses}</td><td class="soft">${m.hesitations} mid-sentence · longest ${m.longest_pause}s</td></tr>
    <tr><td>Repeated words</td><td class="n">${m.repeats}</td><td class="soft">${esc((m.repeated_words || []).join(", "))}</td></tr>
    <tr><td>Vocabulary variety</td><td class="n">${m.vocab_variety}</td><td class="soft">0–1, higher is richer</td></tr></table>
    <p class="soft">Whisper often hides “um/uh”, so pauses are a more reliable signal than the filler count.</p>`;

const turnsHtml = (s) => s.turns.map((t) => `<details><summary>${esc(t.question)}</summary><p class="soft">${esc(t.transcript)}</p>${t.has_audio ? `<div class="row"><button data-play="${t.idx}">Play recording</button></div>` : ""}</details>`).join("");

function bindAudio(s) {
  $app.querySelectorAll("[data-play]").forEach((b) => b.onclick = async () => {
    b.disabled = true; b.textContent = "Loading…";
    try {
      const res = await fetch(apiUrl(`/api/sessions/${s.id}/turns/${b.dataset.play}/audio`), { headers: { "X-Device": deviceId() } });
      if (!res.ok) throw new Error("That recording is no longer on the server.");
      const a = document.createElement("audio");
      a.controls = true; a.autoplay = true; a.src = URL.createObjectURL(await res.blob());
      b.replaceWith(a);
    } catch (e) { b.disabled = false; b.textContent = "Play recording"; alert(nice(e.message)); }
  });
}

// Grading failed: the answer and delivery report are already saved, so only scoring is retried.
function pendingResult(s, r) {
  $app.innerHTML = `<p class="label">Result</p><h1>${esc(s.title)}</h1>
    <div class="box"><p><strong>Your answer is saved. Only the scoring did not finish.</strong></p><p class="soft">${esc(nice(r.error))}</p></div>
    <h2>Delivery</h2>${deliveryTable(r.metrics)}
    <div class="row"><button class="primary" id="regrade">Retry scoring</button><a class="btn" href="#/">Home</a></div>
    <h2>What you said</h2>${turnsHtml(s)}`;
  bindAudio(s);
  document.getElementById("regrade").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "Scoring…";
    try { await api(`/sessions/${s.id}/finish`, { method: "POST" }); route(); }
    catch (e) { fail(e); }
  };
}

async function session(sid) {
  const s = await api(`/sessions/${sid}`);
  const r = s.result;
  if (!s.finished && !r) { go(`#/speak/${sid}?q=${encodeURIComponent(s.question)}&max=${s.max_turns}`); return; }
  if (r && r.pending) { pendingResult(s, r); return; }
  const p = r.parts, m = r.metrics;
  const delta = s.parent_total != null ? ` <span class="soft" style="font-size:1rem">(${r.total - s.parent_total >= 0 ? "+" : ""}${r.total - s.parent_total} vs last try)</span>` : "";
  const row = (name, o) => `<tr><td>${name}</td><td class="n">${o.score}/${o.max}</td><td>${bar(o.score, o.max)}</td></tr>`;
  let h = `<p class="label">Result</p><h1>${esc(s.title)}</h1><p class="big">${r.total}<span class="soft" style="font-size:1rem"> / 100</span>${delta}</p>
    <table>${row("Fluency", { score: r.fluency_points, max: 25 })}${row("Structure", p.structure)}${row("Accuracy", p.accuracy)}${row("Coverage", p.coverage)}${row("Vocabulary", p.vocabulary)}${row("Argument", p.argument)}</table>`;
  h += `<h2>Next time, one target</h2><div class="box"><strong>${esc(r.next_time_focus)}</strong></div>`;
  h += `<h2>What you missed</h2>${li(r.what_i_missed)}`;
  const errs = (p.accuracy.errors || []).filter((e) => e && e.said);
  if (errs.length) h += `<h2>Inaccuracies</h2><ul>${errs.map((e) => `<li>You said “${esc(e.said)}”. Correct: ${esc(e.correct)}</li>`).join("")}</ul>`;
  const bw = (p.vocabulary.better_words || []).filter((e) => e && e.used);
  if (bw.length) h += `<h2>Better words</h2><ul>${bw.map((e) => `<li>${esc(e.used)} → <strong>${esc(e.try)}</strong></li>`).join("")}</ul>`;
  h += `<h2>Delivery</h2>${deliveryTable(m)}`;
  h += `<h2>A stronger version</h2><div class="box"><p>${esc(r.rewrite)}</p></div>`;
  h += `<h2>What you said</h2>${turnsHtml(s)}`;
  h += `<div class="row"><a class="btn primary" href="#/story/${s.story_id}/speak?focus=${encodeURIComponent(r.next_time_focus)}&parent=${sid}">Retry with this focus</a><a class="btn" href="#/">Home</a></div>`;
  $app.innerHTML = h;
  bindAudio(s);
}

async function recall(rid) {
  const r = await api(`/recalls/${rid}`);
  if (r.done) { $app.innerHTML = recallResult(r, r.grade); return; }
  $app.innerHTML = `<p class="label">Recall · ${esc(r.title)}</p><p class="q">${esc(r.question)}</p><textarea id="ans" placeholder="Answer from memory. Don’t look back."></textarea>
    <div class="row"><button class="primary" id="go">Check</button><a class="btn" href="#/">Skip</a></div><div id="rerr"></div>`;
  document.getElementById("go").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "Checking…";
    try { const g = await api(`/recalls/${rid}/answer`, { method: "POST", body: { answer: document.getElementById("ans").value } }); $app.innerHTML = recallResult(r, g); }
    catch (e) {
      ev.target.disabled = false; ev.target.textContent = "Check";
      const box = document.getElementById("rerr");
      box.innerHTML = errBox(e.message);
      box.querySelector(".retry").onclick = () => document.getElementById("go").click();
    }
  };
}
const recallResult = (r, g) => `<p class="label">Recall · ${esc(r.title)}</p><p class="q">${esc(r.question)}</p><p class="big">${g.score}<span class="soft" style="font-size:1rem"> / 10</span></p>
  <p>${esc(g.feedback)}</p>${g.key_points_missed.length ? `<h2>Missed</h2>${li(g.key_points_missed)}` : ""}<h2>Model answer</h2><div class="box">${esc(g.model_answer)}</div><div class="row"><a class="btn primary" href="#/">Home</a></div>`;

async function progress() {
  const p = await api("/progress");
  const sRows = p.sessions.map((s) => `<tr data-session="${s.id}"><td><a href="#/session/${s.id}">${esc(s.day.slice(5))}</a></td><td class="n">${s.pending ? "–" : s.total}</td><td>${s.pending ? `<span class="soft">not scored</span>` : bar(s.total, 100)}</td><td class="n">${s.wpm ?? "–"}</td><td class="n">${s.fillers_per_100 ?? "–"}</td></tr>`).join("");
  const tRows = p.thinks.map((t) => `<tr><td>${esc(t.day.slice(5))}</td><td class="n">${t.score}</td><td>${bar(t.score, 100)}</td><td class="n">${t.hints_used}</td></tr>`).join("");
  const pr = p.predictions; const pt = (pr.happened || 0) + (pr.partly || 0) + (pr.no || 0);
  $app.innerHTML = `<h1>Progress</h1><p class="soft">Streak: ${p.streak} day(s)</p>
    <h2>Speaking</h2>${sRows ? `<table><tr><th>Day</th><th class="n">Score</th><th></th><th class="n">wpm</th><th class="n">fill/100</th></tr>${sRows}</table><p class="soft">Tap a session to reopen its full feedback.</p>` : `<p class="soft">No sessions yet.</p>`}
    <h2>Thinking</h2>${tRows ? `<table><tr><th>Day</th><th class="n">Score</th><th></th><th class="n">Hints</th></tr>${tRows}</table>` : `<p class="soft">No attempts yet.</p>`}
    <h2>Predictions</h2><p>${pt ? `${pr.happened || 0} happened · ${pr.partly || 0} partly · ${pr.no || 0} didn’t (of ${pt})` : "None checked yet."}</p>
    <h2>Recall</h2><p>${p.recall_avg != null ? `Average ${p.recall_avg}/10 over ${p.recall_n} answers` : "None yet."}</p>`;
  $app.querySelectorAll("[data-session]").forEach((tr) => {
    tr.onclick = (e) => { if (!e.target.closest("a")) go(`#/session/${tr.dataset.session}`); };
  });
}

async function adfree() {
  const s = await api("/ads/state");
  const until = s.ad_free_until ? new Date(s.ad_free_until) : null;
  const left = Math.max(0, s.rewarded_to_unlock - s.rewarded_today);
  const when = until ? until.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  $app.innerHTML = `<h1>Ads</h1>
    <p>Ads keep Awaaz free. Watch ${s.rewarded_to_unlock} to go ad-free for ${s.ad_free_hours} hours.</p>
    <div class="box">
      ${until
        ? `<strong>You are ad-free until ${esc(when)}.</strong><p class="soft">Nothing will interrupt you until then.</p>`
        : `<strong>${s.rewarded_today} of ${s.rewarded_to_unlock} watched today.</strong>
           <p class="soft">${left === 1 ? "One more and you are ad-free for the rest of the day." : `${left} more and you are ad-free for ${s.ad_free_hours} hours.`}</p>`}
    </div>
    <h2>Where ads can appear</h2>
    <p class="soft">Only when you ask for more: an extra attempt, a story from the archive, a rapid-fire round. Never while you read, never while you think, never while you record, and never over a score.</p>
    <h2>Would you rather just pay?</h2>
    <p>Prefer to just pay? Leave your email and I'll tell you when that exists.</p>
    <div id="pi"><div class="field"><input id="email" type="email" placeholder="you@example.com" autocomplete="email"><div class="row"><button class="primary" id="pisend">Send</button></div></div></div>
    <div id="pierr"></div>
    <div class="row"><a class="btn" href="#/">Back</a></div>`;

  document.getElementById("pisend").onclick = async (ev) => {
    ev.target.disabled = true; ev.target.textContent = "Sending…";
    try {
      await api("/pay-interest", { method: "POST", body: { email: document.getElementById("email").value } });
      // Same confirmation whether the address was new or already known.
      document.getElementById("pi").innerHTML = `<p class="box">Thank you. I have your address and will write once — when that exists.</p>`;
    } catch (e) {
      ev.target.disabled = false; ev.target.textContent = "Send";
      const box = document.getElementById("pierr");
      box.innerHTML = errBox(e.message);
      box.querySelector(".retry").onclick = () => document.getElementById("pisend").click();
    }
  };
}

async function settings() {
  let h = { version: "?", llm: "?", whisper: "?" };
  try { h = await (await fetch(apiUrl("/api/health"))).json(); } catch {}
  let ads = "";
  try {
    const s = await api("/ads/state");
    ads = s.ad_free_until
      ? `Ad-free until ${new Date(s.ad_free_until).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}.`
      : `Ads keep Awaaz free. Watch ${s.rewarded_to_unlock} to go ad-free for ${s.ad_free_hours} hours.`;
  } catch { ads = "Ads keep Awaaz free. Watch 3 to go ad-free for 24 hours."; }
  $app.innerHTML = `<h1>Settings</h1><p class="soft">Version ${esc(h.version)} · LLM ${esc(h.llm)} · Whisper ${esc(h.whisper)}</p>
    <p class="soft">${esc(ads)} <a href="#/adfree">Details</a></p>
    <div class="row"><button id="upd">Reload latest app files</button><button id="reset">Reset device</button></div>
    <p class="soft">Install: browser menu → “Add to Home screen” / “Install app”.</p>
    <p class="soft">Your progress is tied to this device. Resetting starts a fresh, empty account.</p>
    <p class="soft">Device id: <code>${esc(deviceId())}</code></p>`;
  document.getElementById("reset").onclick = () => {
    if (confirm("Start over on this device? Your scores and history will be hidden.")) {
      localStorage.clear(); location.reload();
    }
  };
  document.getElementById("upd").onclick = async () => { for (const k of await caches.keys()) await caches.delete(k); location.reload(); };
}

// ------------------------------------------------------------------ router
const routes = [
  [/^\/?$/, home],
  [/^\/story\/(\d+)$/, story],
  [/^\/story\/(\d+)\/think$/, think],
  [/^\/story\/(\d+)\/speak$/, speakNew],
  [/^\/speak\/(\d+)$/, speak],
  [/^\/session\/(\d+)$/, session],
  [/^\/recall\/(\d+)$/, recall],
  [/^\/progress$/, progress],
  [/^\/adfree$/, adfree],
  [/^\/settings$/, settings],
];

async function route() {
  clearTimeout(timer);
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, query = ""] = raw.split("?");
  const params = new URLSearchParams(query);
  deviceId();
  for (const [re, fn] of routes) {
    const m = path.match(re);
    if (m) { window.scrollTo(0, 0); try { await fn(...m.slice(1), params); } catch (e) { fail(e); } return; }
  }
  $app.innerHTML = `<h1>Not found</h1><a class="btn" href="#/">Home</a>`;
}
window.addEventListener("hashchange", route);
route();
// A service worker inside the Capacitor WebView serves a stale shell and causes
// white screens, so it is never registered there. The browser PWA keeps it.
if ("serviceWorker" in navigator && !window.Capacitor) navigator.serviceWorker.register("/sw.js").catch(() => {});
