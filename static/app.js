/* Telugu Voice Prompt: page logic.
 * Microphone → 16 kHz frames over a WebSocket → live captions → streamed English → the final prompt.
 * All text is placed with textContent (never innerHTML). */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const SETTINGS_KEY = "tvp.settings";
  const RETRY_MS = 1500;

  // ---------- settings (remembered in this browser) ----------
  const SETTINGS_VERSION = 2;       // v2: translation only by default; the prompt is written only when asked
  const settings = { v: SETTINGS_VERSION, lang: "te", pause: 600, online: false, autoCompose: false, autoCopy: false, style: "prompt" };
  try { Object.assign(settings, JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}); } catch { /* storage blocked: use defaults */ }
  const saveSettings = () => {
    try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch { /* storage blocked: settings last for this visit only */ }
  };
  if (settings.v !== SETTINGS_VERSION) { Object.assign(settings, { v: SETTINGS_VERSION, autoCompose: false }); saveSettings(); }

  let ws = null, wsReady = false, status = null, audio = null;
  let listening = false, composing = false, hearingId = null, level = 0;
  const cards = new Map();          // phrase id → {root, native, en, meta}
  const latencies = [];

  function toast(message) {
    const t = $("toast");
    t.textContent = message; t.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.hidden = true; }, 3200);
  }

  // ---------- status and controls ----------
  function setState() {
    const ready = status && (status.speech === "ready" || status.speech === "asleep");   // asleep wakes on the first sound
    const language = status ? (status.languages.find((l) => l.code === settings.lang) || {}).name || "your language" : "";
    $("mic").disabled = !ready;
    $("stateText").textContent =
      !status ? "Connecting…"
      : !ready ? (status.speech.startsWith("failed") ? "The speech model could not start. See logs/server.log." : "Loading the models…")
      : composing ? "Writing your prompt…"
      : listening && hearingId != null ? "Hearing you…"
      : listening && status.speech !== "ready" ? "Waking the speech model… keep talking"
      : listening ? `Listening. Speak in ${language}.`
      : "Press Space and speak";
  }

  function chip(label, state) {
    return el("span", `chip ${state}`, label);
  }

  function renderStatus() {
    const speech = status.speech === "ready" ? "ok" : status.speech === "asleep" ? "sleep"
      : status.speech.startsWith("failed") ? "bad" : "wait";
    const llmReady = status.llm === "ready";
    const llm = llmReady ? "ok" : status.llm === "asleep" ? "sleep" : status.llm === "starting" ? "wait" : "bad";
    const chips = [
      chip({ ok: "Speech ready", sleep: "Speech asleep · wakes when you speak", wait: "Speech loading" }[speech] || "Speech failed", speech),
      chip(llmReady ? `${status.llm_name} · on this Mac` : llm === "sleep" ? "Language model asleep · wakes when needed"
        : llm === "wait" ? "Language model starting" : `Language model: ${status.llm}`, llm),
    ];
    if (settings.online) chips.push(chip("Online fallback allowed", "ok"));
    $("status").replaceChildren(...chips);
    $("onlineWrap").hidden = !status.online_available;

    const lang = $("lang");
    if (!lang.options.length || lang.options.length !== status.languages.length) {
      lang.replaceChildren(...status.languages.map((l) => { const o = el("option", null, l.name); o.value = l.code; return o; }));
      if (!status.languages.some((l) => l.code === settings.lang)) settings.lang = status.default_lang;
      lang.value = settings.lang;
    }
    if (!$("styles").children.length) {
      Object.entries(status.styles).forEach(([key, label]) => {
        const b = el("button", null, label);
        b.type = "button"; b.dataset.style = key;
        b.addEventListener("click", () => { settings.style = key; saveSettings(); syncControls(); sendConfig(); });
        $("styles").append(b);
      });
    }
    syncControls();
    setState();
  }

  function syncControls() {
    $("pause").value = String(settings.pause);
    $("online").checked = settings.online;
    $("autoCompose").checked = settings.autoCompose;
    $("autoCopy").checked = settings.autoCopy;
    $("styles").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.style === settings.style)));
  }

  async function pollStatus() {
    let settled = false;
    try {
      const r = await fetch("/api/status");
      if (!r.ok) throw new Error(r.statusText);
      status = await r.json();
      renderStatus();
      settled = status.speech !== "loading" && status.llm !== "starting";
    } catch {
      status = null; $("status").replaceChildren(chip("App not reachable", "bad")); setState();
    }
    setTimeout(pollStatus, settled ? 15000 : 2000);
  }

  // ---------- connection ----------
  const send = (message) => { if (wsReady) ws.send(JSON.stringify(message)); };
  const sendConfig = () => send({ type: "config", lang: settings.lang, online: settings.online,
    auto_compose: settings.autoCompose, style: settings.style, pause_ms: settings.pause });

  function connect() {
    ws = new WebSocket(`ws://${location.host}/ws`);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => { wsReady = true; sendConfig(); };
    ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch { /* not for us */ } };
    ws.onclose = () => {
      wsReady = false;
      if (listening) { stop(); toast("Lost the connection to the app. Reconnecting…"); }
      setTimeout(connect, RETRY_MS);
    };
  }

  // ---------- live phrases ----------
  function card(id) {
    let c = cards.get(id);
    if (c) return c;
    const root = el("li", "phrase hearing");
    const native = el("div", "native", "…"); native.lang = settings.lang;
    const en = el("div", "en"), meta = el("div", "meta");
    const drop = el("button", "drop", "×");
    drop.type = "button"; drop.setAttribute("aria-label", "Remove this phrase");
    drop.addEventListener("click", () => { send({ type: "drop", id }); removeCard(id); });
    root.append(native, en, meta, drop);
    $("stream").append(root);
    $("empty").hidden = true;
    root.scrollIntoView({ block: "nearest", behavior: reducedMotion ? "auto" : "smooth" });
    c = { root, native, en, meta };
    cards.set(id, c);
    return c;
  }

  function removeCard(id) {
    const c = cards.get(id);
    if (c) { c.root.remove(); cards.delete(id); }
    $("empty").hidden = cards.size > 0;
  }

  function updateAverage() {
    const last = latencies.slice(-10);
    $("avg").textContent = last.length
      ? `English ready ${(last.reduce((a, b) => a + b, 0) / last.length / 1000).toFixed(1)} s after you pause`
      : "";
  }

  function onMessage(m) {
    const c = m.id != null ? cards.get(m.id) : null;
    switch (m.type) {
      case "speech": hearingId = m.id; card(m.id); setState(); break;
      case "partial": if (c && c.root.classList.contains("hearing")) c.native.textContent = m.text; break;
      case "final":
        if (hearingId === m.id) { hearingId = null; setState(); }
        if (!m.text) { removeCard(m.id); break; }
        { const f = card(m.id);
          f.root.classList.remove("hearing"); f.native.textContent = m.text;
          f.en.classList.add("wait"); f.meta.textContent = `${m.audio_s} s of speech`; }
        break;
      case "en_delta": if (c) c.en.textContent += m.text; break;
      case "en_done":
        if (!c) break;
        c.en.classList.remove("wait"); c.en.textContent = m.text;
        c.meta.textContent = `${(m.latency_ms / 1000).toFixed(1)} s after you paused · ${m.backend}`;
        latencies.push(m.latency_ms); updateAverage();
        break;
      case "en_error": if (c) { c.en.classList.remove("wait"); c.en.classList.add("err"); c.en.textContent = m.message; } break;
      case "prompt_start": composing = true; $("prompt").value = ""; $("prompt").classList.add("busy"); $("compose").disabled = true; setState(); break;
      case "prompt_delta": { const p = $("prompt"); p.value += m.text; p.scrollTop = p.scrollHeight; break; }
      case "prompt_done":
        composing = false; $("prompt").value = m.text; $("prompt").classList.remove("busy"); $("compose").disabled = false;
        $("backend").textContent = `${(m.ms / 1000).toFixed(1)} s · ${m.backend}`;
        setState(); loadHistory();
        if (settings.autoCopy) copyPrompt();
        break;
      case "prompt_error": composing = false; $("prompt").classList.remove("busy"); $("compose").disabled = false; setState(); toast(m.message); break;
      case "error": toast(m.message); break;
      default: break;
    }
  }

  // ---------- microphone ----------
  async function start() {
    if (listening || !status || !["ready", "asleep"].includes(status.speech)) return;
    fetch("/api/wake", { method: "POST" })                               // start loading while the mic opens
      .then((r) => r.json()).then((s) => { status = s; renderStatus(); }).catch(() => {});
    if (!wsReady) { toast("Still connecting. Try again in a second."); return; }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch (err) {
      toast(err.name === "NotAllowedError" ? "The microphone is blocked. Allow it for this page from the address bar." : "No microphone found.");
      return;
    }
    let ctx;
    try { ctx = new AudioContext({ sampleRate: 16000, latencyHint: "interactive" }); } catch { ctx = new AudioContext(); }
    try {
      await ctx.audioWorklet.addModule("/static/worklet.js");
    } catch {
      stream.getTracks().forEach((t) => t.stop()); ctx.close();
      toast("This browser can't capture audio here. Use a recent Chrome or Safari.");
      return;
    }
    const node = new AudioWorkletNode(ctx, "capture");
    node.port.onmessage = (e) => { level = e.data.rms; if (wsReady) ws.send(e.data.pcm); };
    const mute = ctx.createGain(); mute.gain.value = 0;          // keeps the audio graph running without playing anything
    ctx.createMediaStreamSource(stream).connect(node).connect(mute).connect(ctx.destination);
    audio = { stream, ctx };
    listening = true;
    $("mic").setAttribute("aria-pressed", "true"); $("mic").setAttribute("aria-label", "Stop listening");
    setState(); requestAnimationFrame(drawRing);
  }

  function stop() {
    if (!listening) return;
    listening = false; level = 0;
    audio.stream.getTracks().forEach((t) => t.stop()); audio.ctx.close(); audio = null;
    send({ type: "stop" });
    $("mic").setAttribute("aria-pressed", "false"); $("mic").setAttribute("aria-label", "Start listening");
    setState();
  }
  const toggle = () => (listening ? stop() : start());

  // ---------- voice ring ----------
  const ring = $("ring"), g = ring.getContext("2d");
  let colors = {}, smooth = 0;
  const readColors = () => {
    const css = getComputedStyle(document.documentElement);
    colors = { gold: css.getPropertyValue("--gold").trim(), muted: css.getPropertyValue("--muted").trim() };
  };
  readColors();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", readColors);

  function drawRing(now) {
    const size = ring.width, c = size / 2, bars = 72, inner = 112;
    g.clearRect(0, 0, size, size);
    if (!listening) return;
    smooth += (Math.min(1, level * 9) - smooth) * 0.25;
    g.lineCap = "round"; g.lineWidth = 4;
    g.strokeStyle = hearingId != null ? colors.gold : colors.muted;
    g.globalAlpha = 0.3 + 0.7 * smooth;
    for (let i = 0; i < bars; i++) {
      const a = (i / bars) * Math.PI * 2;
      const wave = reducedMotion ? 0.7 : (0.5 + 0.5 * Math.sin(i * 0.9 + now / 140)) * (0.6 + 0.4 * Math.sin(i * 2.3 + now / 260));
      const len = 6 + smooth * 110 * wave;
      g.beginPath();
      g.moveTo(c + Math.cos(a) * inner, c + Math.sin(a) * inner);
      g.lineTo(c + Math.cos(a) * (inner + len), c + Math.sin(a) * (inner + len));
      g.stroke();
    }
    g.globalAlpha = 1;
    requestAnimationFrame(drawRing);
  }

  // ---------- prompt tools ----------
  async function copyPrompt() {
    const text = $("prompt").value.trim();
    if (!text) { toast("Nothing to copy yet."); return; }
    try { await navigator.clipboard.writeText(text); toast("Prompt copied. Paste it into your AI."); }
    catch { $("prompt").select(); toast("Press ⌘C to copy (the browser blocked automatic copy)."); }
  }

  async function copyAll(field, name) {          // every phrase's Telugu or English, in order
    const text = [...cards.values()].map((c) => c[field]).filter((el) => !el.classList.contains("err") && !el.classList.contains("wait"))
      .map((el) => el.textContent.trim()).filter((t) => t && t !== "…").join(" ");
    if (!text) { toast(`No ${name} yet.`); return; }
    try { await navigator.clipboard.writeText(text); toast(`${name} copied.`); }
    catch { toast(`The browser blocked copying. Select the ${name} and press ⌘C.`); }
  }

  function compose() {
    if (composing) return;
    if (!cards.size) { toast("Say something first, then I can write the prompt."); return; }
    send({ type: "compose", style: settings.style });
  }

  function clearAll() {
    send({ type: "clear" });
    cards.forEach((c) => c.root.remove()); cards.clear(); latencies.length = 0;
    $("prompt").value = ""; $("backend").textContent = ""; $("empty").hidden = false; updateAverage();
  }

  async function loadHistory() {
    let items = [];
    try {
      const r = await fetch("/api/history?limit=20");
      if (r.ok) items = await r.json();
    } catch { return; }                                  // history is optional: the page works without it
    $("historyBox").hidden = !items.length;
    $("history").replaceChildren(...items.map((item) => {
      const li = el("li"), b = el("button");
      b.type = "button";
      b.append(el("span", "when", new Date(item.at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })),
               el("span", "text", item.prompt));
      b.addEventListener("click", () => { $("prompt").value = item.prompt; toast("Loaded into the prompt box."); });
      li.append(b);
      return li;
    }));
  }

  // ---------- wiring ----------
  $("mic").addEventListener("click", toggle);
  $("compose").addEventListener("click", compose);
  $("copy").addEventListener("click", copyPrompt);
  $("copyEnglish").addEventListener("click", () => copyAll("en", "English"));
  $("copyNative").addEventListener("click", () => copyAll("native", "Telugu"));
  $("clear").addEventListener("click", clearAll);
  $("lang").addEventListener("change", (e) => { settings.lang = e.target.value; saveSettings(); sendConfig(); setState(); });
  $("pause").addEventListener("change", (e) => { settings.pause = Number(e.target.value); saveSettings(); sendConfig(); });
  $("online").addEventListener("change", (e) => { settings.online = e.target.checked; saveSettings(); sendConfig(); if (status) renderStatus(); });
  $("autoCompose").addEventListener("change", (e) => { settings.autoCompose = e.target.checked; saveSettings(); sendConfig(); });
  $("autoCopy").addEventListener("change", (e) => { settings.autoCopy = e.target.checked; saveSettings(); });

  addEventListener("keydown", (e) => {
    const typing = /^(TEXTAREA|INPUT|SELECT|BUTTON)$/.test(document.activeElement.tagName);
    if (e.code === "Space" && !typing) { e.preventDefault(); toggle(); }
    else if (e.key === "Escape" && listening) stop();
    else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); compose(); }
    else if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "c") { e.preventDefault(); copyPrompt(); }
  });

  setState(); pollStatus(); connect(); loadHistory();
})();
