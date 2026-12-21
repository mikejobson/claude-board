// Settings for Claude Board, shared by the board's Settings page (on the Pi's
// touchscreen) and settings.html (from a phone or computer, with the PIN).
//
//   BoardSettings(root, { pin: () => "123456" | null, osk: true|false, nav: true|false | () => bool,
//                         onChange: settings => {}, onActivity: () => {}, extraChecks: () => [rows] })
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const PAGE_NAMES = { home: "Home", sessions: "Sessions", usage: "Usage", status: "Status", news: "News", weather: "Weather" };
  const SAVER_NAMES = { 0: "Off", 15: "15 min", 30: "30 min", 60: "1 hour", 120: "2 hours" };
  const FINISHED_NAMES = { 0: "Off", 1: "1 min", 2: "2 min", 5: "5 min", 10: "10 min" };
  const SECTIONS = [["loc", "Weather"], ["screen", "Screen"], ["alerts", "Alerts"], ["apps", "Apps"], ["computers", "Computers"], ["check", "Check"]];

  window.APP_ICONS = {
    home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11.5L12 4l9 7.5M5.5 10v10h13V10M10 20v-5.5h4V20"/></svg>',
    chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v16h16M8 16v-4M12.5 16V8M17 16v-6"/></svg>',
    camera: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h4l2-3h6l2 3h4v11H3z"/><circle cx="12" cy="13" r="3.5"/></svg>',
    music: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="18" r="3"/><circle cx="17" cy="16" r="3"/><path d="M10 18V6l10-2v12"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/></svg>',
    globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c5 5.5 5 12.5 0 18M12 3c-5 5.5-5 12.5 0 18"/></svg>',
  };

  // ---------- on-screen keyboard (the Pi has no other) ----------
  // One at a time, for the settings' text boxes and for the apps. opts: key(k) gets a character or
  // "back", "clear", "go"; go: the label of the enter key; caps: start with a capital; onClose.
  const LAYERS = {
    letters: ["1234567890", "qwertyuiop", "asdfghjkl'", "⇧zxcvbnm-⌫"],
    symbols: ["1234567890", "!@£$%^&*()", "_=+[]{}#~\\", ";\"|<>?`€⌫"],
  };
  window.BoardKeys = {
    el: null, opts: null,
    open(opts) {
      this.close();
      let layer = "letters", shift = !!opts.caps;
      const el = this.el = document.createElement("div");
      this.opts = opts;
      el.className = "osk";
      const draw = () => {
        const key = (k, label = k, cls = "") => `<button class="${cls}" data-k="${esc(k)}">${esc(label)}</button>`;
        el.innerHTML = LAYERS[layer].map(r => `<div>${[...r].map(k => k === "⇧" ? key("shift", "⇧", "wide" + (shift ? " primary" : "")) : k === "⌫" ? key("back", "⌫", "wide")
          : key(shift && layer === "letters" ? k.toUpperCase() : k)).join("")}</div>`).join("")
          + `<div>${key("layer", layer === "letters" ? "#+=" : "abc", "wide")}${[",", ".", "/", ":"].map(k => key(k)).join("")}${key(" ", "space", "space")}
            ${key("clear", "Clear", "wide")}${key("go", opts.go || "Enter", "wide primary")}${key("close", "Hide", "wide")}</div>`;
      };
      draw();
      document.body.appendChild(el);
      el.addEventListener("mousedown", e => e.preventDefault());   // the text box keeps the focus, also one inside an app
      el.addEventListener("click", e => {
        const k = e.target.closest("[data-k]")?.dataset.k; if (!k) return;
        e.stopPropagation();
        if (k === "close") return this.close();
        if (k === "shift") { shift = !shift; return draw(); }
        if (k === "layer") { layer = layer === "letters" ? "symbols" : "letters"; return draw(); }
        opts.key(k);
        if (shift && k.length === 1) { shift = false; draw(); }
      });
    },
    close() {
      if (!this.el) return;
      this.el.remove(); this.el = null;
      const o = this.opts; this.opts = null;
      o.onClose?.();
    },
  };

  function ago(sec) {
    if (sec == null) return "never";
    const m = Math.round(sec / 60);
    if (m < 1) return "just now";
    if (m < 60) return m + " min ago";
    const h = Math.round(m / 60);
    return h < 48 ? h + " h ago" : Math.round(h / 24) + " days ago";
  }
  const shift = (t, mins) => {   // "23:00" + 30 -> "23:30", wrapping at midnight
    const [h, m] = t.split(":").map(Number), v = ((h * 60 + m + mins) % 1440 + 1440) % 1440;
    return String(Math.floor(v / 60)).padStart(2, "0") + ":" + String(v % 60).padStart(2, "0");
  };

  window.BoardSettings = function (root, opts = {}) {
    let state = null, results = [], searching = false, message = "", health = null, section = "loc", removing = null, app = null;
    let pairAddr = null, pairPoll = null, pairedBefore = 0;
    let draft = { name: "", url: "", icon: "home" }, typing = null;   // the app being added
    const paged = () => typeof opts.nav === "function" ? !!opts.nav() : !!opts.nav;
    const repo = () => app?.repo || "mikejobson/claude-board";
    const getCmd = args => `curl -fsSL https://raw.githubusercontent.com/${repo()}/main/get.sh | bash -s -- ${args}`;
    const press = () => state?.local ? "Tap" : "Click";

    async function copy(text, button, done) {
      let ok = false;
      try { await navigator.clipboard.writeText(text); ok = true; }
      catch {   // plain http isn't a secure context, so there's no clipboard API: copy a selection instead
        const t = Object.assign(document.createElement("textarea"), { value: text });
        t.style.cssText = "position:fixed;opacity:0"; document.body.appendChild(t); t.select();
        try { ok = document.execCommand("copy"); } catch { }
        t.remove();
      }
      const code = button?.parentElement?.querySelector(".set-cmd");
      if (ok) {
        note(done || "Copied");
        if (code) { code.classList.add("copied"); setTimeout(() => code.classList.remove("copied"), 1500); }
      } else if (code) {   // leave it selected, ready for the keyboard shortcut
        getSelection().selectAllChildren(code);
        note("Selected. Press ⌘C (or Ctrl+C) to copy it.");
      } else note("Couldn't copy. Select the command and copy it yourself.");
    }
    function watchPairing() {   // from another device there's no live board feed, so look for the new computer
      clearInterval(pairPoll);
      pairedBefore = (state.machines || []).length;
      pairPoll = setInterval(async () => {
        await checkHealth();
        if (!state.pairing) {
          clearInterval(pairPoll); pairPoll = null;
          const ms = state.machines || [];
          if (ms.length > pairedBefore) note(`Paired ${ms[ms.length - 1].name}.`);
        }
      }, 3000);
    }

    async function api(path, body) {
      const headers = { "X-Board": "1" };
      const pin = opts.pin?.();
      if (pin) headers["X-PIN"] = pin;
      if (body) headers["Content-Type"] = "application/json";
      const r = await fetch(path, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify(body), cache: "no-store" });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw Object.assign(new Error(j.error || "Request failed (" + r.status + ")"), { status: r.status });
      return j;
    }

    async function load() {
      state = await api("api/settings");
      render();
      opts.onChange?.(state.settings);
      checkHealth();
    }
    function note(text) {
      message = text; render();
      clearTimeout(note.t); note.t = setTimeout(() => { message = ""; render(); }, 4000);
    }
    async function save(change, text) {
      try {
        const out = await api("api/settings", change);
        state = { ...state, ...out };
        opts.onChange?.(state.settings);
        note(text || "Saved");
        return true;
      } catch (e) { note(e.message); return false; }
    }
    async function action(path, body, text) {
      try { state = { ...state, ...(await api(path, body || {})) }; if (text) note(text); else render(); }
      catch (e) { note(e.message); }
    }
    async function checkHealth() {
      try { health = await api("api/health"); } catch (e) { health = { error: e.message }; }
      if (state && health.machines) state.machines = health.machines;
      if (state && "pairing" in health) state.pairing = health.pairing;
      if (health.update) app = health.update;
      renderChecks();
      renderUpdate();
      if (section === "computers") renderComputers();
    }
    async function search() {
      const q = root.querySelector(".set-town").value.trim();
      if (q.length < 2) return;
      searching = true; results = []; message = ""; render();
      try {
        const j = await api("api/geocode?q=" + encodeURIComponent(q));
        results = j.results || [];
        if (!results.length) message = `No places called “${q}”. Try a nearby town.`;
      } catch (e) { message = e.message; }
      searching = false; render();
    }

    // ---------- rendering ----------
    const seg = (items, on, attr) => `<div class="set-seg">${items.map(([v, t]) =>
      `<button class="${String(on) === String(v) ? "on" : ""}" data-${attr}="${esc(v)}">${esc(t)}</button>`).join("")}</div>`;
    const toggle = (on, attr) => `<button class="set-toggle ${on ? "on" : ""}" data-${attr}="${on ? 0 : 1}" aria-label="Switch"><i></i></button>`;

    function render() {
      if (!state) { root.innerHTML = `<div class="set-card"><div class="set-quiet">Loading settings…</div></div>`; return; }
      const s = state.settings, q = root.querySelector(".set-town")?.value || "";
      const host = state.host || {};
      const url = `http://${host.mdns}:${host.port}/settings`;
      root.classList.toggle("set-paged", paged());
      root.dataset.sec = section;
      root.innerHTML = `
      ${paged() ? `<nav class="set-nav">${SECTIONS.map(([k, t]) => `<button class="${k === section ? "on" : ""}" data-nav="${k}">${t}</button>`).join("")}
        <div class="set-msg">${esc(message)}</div></nav>` : `<div class="set-msg set-msg-top">${esc(message)}</div>`}
      <section class="set-card set-loc" data-for="loc">
        <span class="set-label">Weather location</span>
        <div class="set-place"><b>${esc(s.location.name)}</b><span>${esc(s.location.detail || `${s.location.lat}, ${s.location.lon}`)}</span></div>
        <form class="set-search"><input class="set-q set-town" placeholder="Search for a town or city" autocomplete="off" ${opts.osk ? "readonly inputmode=\"none\"" : ""} value="${esc(q)}">
          <button class="set-btn primary" type="submit">${searching ? "…" : "Search"}</button></form>
        <div class="set-results">${results.map((r, i) => `<button class="set-result" data-pick="${i}"><b>${esc(r.name)}</b><span>${esc(r.detail)}</span></button>`).join("")}</div>
      </section>
      <section class="set-card set-units" data-for="loc">
        <span class="set-label">Units</span>
        ${seg([["metric", "°C · km/h"], ["imperial", "°F · mph"]], s.units, "units")}
        <span class="set-label">Weather warnings</span>
        ${seg([["all", "Warnings + forecast"], ["official", "Official only"], ["off", "Off"]], s.weather_alerts, "wxalerts")}
        <div class="set-note">Official warnings come from the national weather service (in Europe through MeteoAlarm, in the US
          from the National Weather Service). Forecast alerts are worked out from the forecast: strong gusts, heavy rain, snow, ice, frost or heat in the next 24 hours.</div>
      </section>
      <section class="set-card set-display" data-for="screen">
        <span class="set-label">Screensaver after</span>
        ${seg((state.saver_choices || [0, 15, 30, 60, 120]).map(m => [m, SAVER_NAMES[m] || m + " min"]), s.screensaver_minutes, "saver")}
        <div class="set-note">Starts when nobody has touched the screen and Claude Code isn't running.</div>
        <span class="set-label">Pages that rotate</span>
        <div class="set-chips">${(state.pages || Object.keys(PAGE_NAMES)).map(p =>
          `<button class="${s.rotate.includes(p) ? "on" : ""}" data-rotate="${p}">${PAGE_NAMES[p] || p}</button>`).join("")}</div>
        <div class="set-note">Sessions only comes round while Claude Code has something going on.</div>
      </section>
      <section class="set-card set-night" data-for="screen">
        <span class="set-label">Night mode</span>
        ${seg([["off", "Off"], ["dim", "Dim"], ["sleep", "Screen off"]], s.night_mode, "night")}
        <div class="set-times">
          <div><span>From</span><button class="set-btn" data-time="night_start:-30">−</button><b>${esc(s.night_start)}</b><button class="set-btn" data-time="night_start:30">+</button></div>
          <div><span>Until</span><button class="set-btn" data-time="night_end:-30">−</button><b>${esc(s.night_end)}</b><button class="set-btn" data-time="night_end:30">+</button></div>
        </div>
        <div class="set-note">${s.night_mode === "sleep"
          ? "At night the screensaver comes on after 5 minutes, and then the screen turns off. Touch it to wake it. Alerts turn it back on."
          : s.night_mode === "dim" ? "At night everything is shown much darker, and the screensaver comes on after 5 minutes. Alerts still show."
          : "The board looks the same day and night."}</div>
      </section>
      <section class="set-card set-alerts" data-for="alerts">
        <span class="set-label">When Claude Code needs you</span>
        <div class="set-remote">${toggle(s.alert_needs_you, "needs")}
          <div>${s.alert_needs_you ? "On. When a session waits for your permission, a question or a plan review for more than a few seconds, the board shows it, and wakes from the screensaver or night mode."
            : "Off. Sessions waiting for you still show on the Sessions page."}</div></div>
        <span class="set-label">When a task finishes</span>
        ${seg((state.finished_choices || [0, 1, 2, 5, 10]).map(m => [m, m ? (FINISHED_NAMES[m] || m + " min") + "+" : "Off"]), s.alert_finished, "finished")}
        <div class="set-note">${s.alert_finished ? `Shows when a reply that took ${s.alert_finished} minute${s.alert_finished > 1 ? "s" : ""} or more is done, so quick back-and-forth doesn't set it off.` : "Off."}</div>
        <div class="set-note">These need Claude Code's hooks on each computer, which the installer adds. Sessions that were already open when you installed start reporting after a restart.</div>
      </section>
      ${renderApps()}
      <section class="set-card set-computers" data-for="computers"><div class="set-comp"></div>
        <span class="set-label">Change settings from your phone or computer</span>
        <div class="set-remote">${toggle(s.remote, "remote")}
          <div>${s.remote
            ? `Open <b>${esc(url)}</b>${host.ip ? ` or <b>http://${esc(host.ip)}:${host.port}/settings</b>` : ""}${state.local ? "" : ". You're using it now: turning it off closes this page."}`
            : "Off. Turn on to open these settings from another device on your network."}</div>
        </div>
        ${s.remote && state.pin ? `<div class="set-pin"><span>PIN</span><b>${esc(state.pin)}</b><button class="set-btn" data-newpin>New PIN</button></div>` : ""}
      </section>
      <section class="set-card set-pairing" data-for="computers"></section>
      <section class="set-card set-check" data-for="check">
        <span class="set-label">Connection check</span>
        <div class="set-rows"></div>
      </section>
      <section class="set-card set-update" data-for="check"></section>`;
      renderComputers();
      renderChecks();
      renderUpdate();
    }

    function addresses() {
      const h = state.host || {};
      return [h.tailscale_name, h.mdns, h.ip, h.tailscale_ip].filter(Boolean);
    }
    function renderComputers() {
      const box = root.querySelector(".set-comp"), pbox = root.querySelector(".set-pairing"); if (!box || !state) return;
      const ms = state.machines || [], now = Date.now() / 1000, p = state.pairing;
      const list = ms.map(m => {
        const seen = m.seen_at ? now - m.seen_at : null;
        const st = seen == null ? "bad" : seen < 600 ? "ok" : "warn";
        return `<div class="set-row ${st}"><i></i><div><b>${esc(m.name)}</b><span>${seen == null ? "Nothing received yet" : "Last upload " + ago(seen)}${m.hooks_at ? "" : " · no session alerts yet"}</span></div>
          <button class="set-btn small ${removing === m.id ? "danger" : ""}" data-remove="${esc(m.id)}">${removing === m.id ? press() + " to remove" : "Remove"}</button></div>`;
      }).join("") || `<div class="set-quiet">No computers paired yet.</div>`;
      const addrs = addresses(), host = state.host || {}, tail = host.tailscale_name || host.tailscale_ip;
      if (!addrs.includes(pairAddr)) pairAddr = addrs[0] || "your-pi.local";
      const tailNote = tail ? "The Tailscale name works from anywhere on your tailnet; the others only at home."
        : "With Tailscale on this Pi, its Tailscale name would work from anywhere too.";
      let pair;
      if (p && p.until > now) {
        const mins = Math.max(1, Math.round((p.until - now) / 60));
        const code = `<div class="set-code"><b>${esc(p.code.slice(0, 3))} ${esc(p.code.slice(3))}</b><small>code for the next<br>${mins} min</small></div>`;
        pair = state.local
          ? `<span class="set-label">Pair a computer</span><div class="set-pair">${code}
            <div class="set-note">On the computer, open Terminal, run this, then type the code. It's in the README at github.com/${esc(repo())} to copy,
              or open these settings on the computer (Change settings from your phone or computer) to copy it from there.</div>
            <code class="set-cmd">${esc(getCmd("--pair " + pairAddr))}</code>
            ${addrs.length > 1 ? `<div class="set-note">Other addresses for this board: ${addrs.filter(a => a !== pairAddr).slice(0, 2).map(a => `<code>${esc(a)}</code>`).join(", ")}. ${tailNote}</div>` : ""}
            <button class="set-btn" data-pair="0">Cancel</button></div>`
          : `<span class="set-label">Pair a computer</span><div class="set-pair">${code}
            <div class="set-note">In Terminal on the computer you're adding, run this. The code is in it, so there's nothing to type.</div>
            <div class="set-copy"><code class="set-cmd">${esc(getCmd(`--pair ${pairAddr} --code ${p.code}`))}</code>
              <button class="set-btn primary" data-copy="${esc(getCmd(`--pair ${pairAddr} --code ${p.code}`))}">Copy</button></div>
            ${addrs.length > 1 ? `<span class="set-label">The board's address in the command</span>
              <div class="set-chips set-addrs">${addrs.slice(0, 4).map(a => `<button class="${a === pairAddr ? "on" : ""}" data-addr="${esc(a)}">${esc(a)}</button>`).join("")}</div>
              <div class="set-note">${tailNote}</div>` : ""}
            <div class="set-note">This page notices when the computer has paired. To use the code on the computer instead, leave out <code>--code ${esc(p.code)}</code> and type it when asked.</div>
            <button class="set-btn" data-pair="0">Cancel</button></div>`;
      } else pair = `<span class="set-label">Pair a computer</span>
          <div class="set-note">Each computer you pair sends its Claude Code usage and sessions here. The board adds them all up, and shows each one's sessions.</div>
          <button class="set-btn primary" data-pair="1">Pair a computer</button>
          <div class="set-note">You'll get a ${state.local ? "code to type on the computer" : "command to copy to the computer"}. It works once, for 10 minutes.</div>
          ${state.local ? "" : `<span class="set-label">A computer that's already paired</span>
          <div class="set-note">It updates itself after the board does. To update it by hand, run this on it:</div>
          <div class="set-copy"><code class="set-cmd">${esc(getCmd("--update"))}</code><button class="set-btn" data-copy="${esc(getCmd("--update"))}">Copy</button></div>
          <div class="set-note">To take Claude Board off it, run the same with <code>--uninstall</code>, then remove it above.</div>`}`;
      box.innerHTML = `<span class="set-label">Computers sending to this board</span><div class="set-rows">${list}</div>`;
      if (pbox) pbox.innerHTML = pair;
    }

    function renderUpdate() {
      const box = root.querySelector(".set-update"); if (!box) return;
      const u = app;
      if (!u) { box.innerHTML = `<span class="set-label">Claude Board version</span><div class="set-quiet">Checking…</div>`; return; }
      const now = Date.now() / 1000, local = state?.local;
      let status;
      if (u.state === "installing") status = `<div class="set-upd busy"><b>${esc(u.message || "Installing…")}</b></div>`;
      else if (u.available) status = `<div class="set-upd new"><b>Version ${esc(u.latest)} is available</b>
          ${u.notes?.length ? `<ul>${u.notes.slice(0, 5).map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
          ${local ? `<button class="set-btn primary" data-update="install">Update now</button>
            <div class="set-note">Takes about a minute. If the new version doesn't start, the board goes back to this one by itself.</div>`
            : `<div class="set-note">Updates start on the board's own screen: More, Settings, Check.</div>`}</div>`;
      else status = `<div class="set-upd"><span>${u.error ? esc(u.error) : u.checked_at ? `Up to date. Checked ${ago(now - u.checked_at)}.` : "Not checked yet."}</span>
          <button class="set-btn small" data-update="check">Check now</button></div>`;
      const last = u.last && !u.available && u.state !== "installing"
        ? `<div class="set-row ${u.last.ok ? "ok" : "warn"}"><i></i><div><b>${esc(u.last.message)}</b><span>${ago(now - u.last.at)}</span></div></div>` : "";
      const failed = u.state === "failed" && u.message ? `<div class="set-row bad"><i></i><div><b>${esc(u.message)}</b></div></div>` : "";
      const comps = (state?.machines || []).map(m => {
        const same = m.version === u.version, older = m.version && !same;
        const st = !m.version ? "warn" : same ? "ok" : m.update_error ? "bad" : "warn";
        const text = !m.version ? "Version not reported yet (it reports after its next upload)."
          : same ? `${esc(m.version)}` : m.update_error ? `${esc(m.version)}. ${esc(m.update_error)}`
          : `${esc(m.version)}. It updates itself to ${esc(u.version)} after its next upload.`;
        return `<div class="set-row ${st}"><i></i><div><b>${esc(m.name)}</b><span>${text}</span>${older && m.update_error ? `<small>Or run this on it: <code>${esc(getCmd("--update"))}</code></small>` : ""}</div></div>`;
      }).join("");
      box.innerHTML = `<span class="set-label">Claude Board version</span>
        <div class="set-ver"><b>${esc(u.version)}</b><span>on this board</span></div>
        ${status}${failed}${last}
        ${comps ? `<span class="set-label">Computers</span><div class="set-rows">${comps}</div>` : ""}`;
    }

    function renderChecks() {
      const box = root.querySelector(".set-check .set-rows"); if (!box) return;
      const h = health;
      if (!h) { box.innerHTML = `<div class="set-quiet">Checking…</div>`; return; }
      if (h.error) { box.innerHTML = `<div class="set-quiet">${esc(h.error)}</div>`; return; }
      const age = t => t ? h.now - t : null;
      const addr = h.host?.mdns || "this-pi.local";
      const rows = [];
      const ms = h.machines || [];
      if (!ms.length) rows.push(h.usage_at
        ? ["warn", "Computers", "Usage arrives the old way (ssh).", `Re-run the installer to pair: <code>./install.sh ${esc(h.user)}@${esc(addr)}</code>`]
        : ["bad", "Computers", "None paired yet.", `${press()} Pair a computer under Computers.`]);
      for (const m of ms) {
        const a = age(m.usage_at);
        rows.push(a == null ? ["bad", esc(m.name), "Paired, but nothing received yet.", "Is it on, and on this network or your tailnet? Check <code>~/.claude-board/collect.log</code> on it."]
          : a < 600 ? ["ok", esc(m.name), `Last upload ${ago(a)}${m.hooks_at ? "; session alerts working" : ""}.`, m.hooks_at ? "" : "Session alerts start once Claude Code runs there with the hooks: restart sessions that were open during the install."]
          : ["warn", esc(m.name), `Last upload ${ago(a)}.`, a < 86400 ? "Uploads pause while it sleeps and resume when it wakes."
            : "Is it on? If it is, check <code>~/.claude-board/collect.log</code> on it, or pair it again under Computers."]);
      }
      const pa = age(h.plan_at);
      rows.push(pa == null ? ["bad", "Plan limits", "Not reported yet.", "They come from Claude Code's status line: use Claude Code once. If they still don't appear, run the installer again (it sets up the status line)."]
        : pa < 6 * 3600 ? ["ok", "Plan limits", `Reported ${ago(pa)}.`]
        : ["warn", "Plan limits", `Last reported ${ago(pa)}.`, "They update whenever you use Claude Code."]);
      rows.push(h.weather_error && !h.weather_at ? ["bad", "Weather", "Can't reach Open-Meteo.", esc(h.weather_error)]
        : h.weather_error ? ["warn", "Weather", `Last update ${ago(age(h.weather_at))}; the latest attempt failed.`, esc(h.weather_error)]
        : h.alerts_error ? ["warn", "Weather", `Updated ${ago(age(h.weather_at))}, but official warnings couldn't be fetched.`, esc(h.alerts_error)]
        : h.weather_at ? ["ok", "Weather", `Updated ${ago(age(h.weather_at))}.`] : ["warn", "Weather", "Fetching…"]);
      const ne = h.news_errors || [];
      rows.push(!h.news_at ? ["warn", "News", "Fetching…"]
        : ne.length ? ["warn", "News", "Some sources failed.", esc(ne.join("; "))]
        : ["ok", "News", `Updated ${ago(age(h.news_at))}.`]);
      rows.push(...(opts.extraChecks?.() || []));
      box.innerHTML = rows.map(([st, name, text, fix]) => `<div class="set-row ${st}"><i></i><div><b>${name}</b><span>${text}</span>${fix ? `<small>${fix}</small>` : ""}</div></div>`).join("");
    }

    // ---------- typing on the board ----------
    function openOsk(input) {
      if (!opts.osk) return;
      const town = input.matches(".set-town"), draftKey = input.dataset.draft;
      const find = () => root.querySelector(town ? ".set-town" : `[data-draft="${draftKey}"]`);   // drawing the page again replaces it
      BoardKeys.open({
        go: town ? "Search" : draftKey === "name" ? "Next" : "Add", caps: town || draftKey === "name", onClose: () => { typing = null; find()?.classList.remove("typing"); },
        key: k => {
          opts.onActivity?.();
          const el = find(); if (!el) return;
          if (k === "go") {
            if (draftKey === "name") return openOsk(root.querySelector('[data-draft="url"]'));
            closeOsk();
            return town ? search() : addApp();
          }
          el.value = k === "back" ? el.value.slice(0, -1) : k === "clear" ? "" : (el.value + k).slice(0, town ? 60 : 300);
          el.scrollLeft = el.scrollWidth;
          if (draftKey) draft[draftKey] = el.value;
        },
      });
      typing = draftKey || null;   // after open(), which closes the last one
      find().classList.add("typing");
    }
    function closeOsk() { BoardKeys.close(); }

    // ---------- your own web apps ----------
    const appList = () => state.settings.apps || [];
    async function addApp() {
      if (!draft.url.trim()) return note("Type the app's address first.");
      if (await save({ apps: [...appList(), { ...draft }] }, "Added. Swipe past the last page to see it.")) { draft = { name: "", url: "", icon: "home" }; render(); }
    }
    const changeApp = (id, change, text) => save({ apps: appList().map(a => a.id === id ? { ...a, ...change } : a) }, text);
    function renderApps() {
      const s = state.settings, apps = appList(), max = state.max_apps || 6;
      const ro = opts.osk ? 'readonly inputmode="none"' : "";
      return `
      <section class="set-card set-apps" data-for="apps">
        <span class="set-label">Your apps</span>
        ${apps.length ? `<div class="set-rows">${apps.map((a, i) => `<div class="set-app"><span class="ic">${APP_ICONS[a.icon] || APP_ICONS.globe}</span>
          <div class="nm"><b>${esc(a.name)}</b><span>${esc(a.url)}</span></div>
          <div class="bt">${i ? `<button class="set-btn small" data-appup="${a.id}" aria-label="Move up">↑</button>` : ""}
            <button class="set-btn small ${a.rotate ? "on" : ""}" data-approtate="${a.id}">${a.rotate ? "✓ " : ""}Rotates</button>
            <button class="set-btn small ${removing === a.id ? "danger" : ""}" data-appdel="${a.id}">${removing === a.id ? press() + " to remove" : "Remove"}</button></div></div>`).join("")}</div>
          <span class="set-label">Back to the board after</span>
          ${seg((state.return_choices || [1, 2, 5, 15, 0]).map(m => [m, m ? m + " min" : "Never"]), s.app_return, "return")}
          <div class="set-note">Counted from the last touch. Alerts, night mode and the screensaver work over apps too.</div>`
          : `<div class="set-note">Web pages from your own network, such as Home Assistant, full screen on the board. Add one to get started.</div>`}
        <div class="set-note">On the board, swipe left past Weather, or right from Home. In an app, swipe in from the left or right edge
          for the next one, or up from the bottom edge to go back to the board. They're under More too.</div>
      </section>
      <section class="set-card set-newapp" data-for="apps">
        <span class="set-label">Add an app</span>
        ${apps.length >= max ? `<div class="set-note">The board can hold ${max}. Remove one to add another.</div>` : `<form class="set-addapp">
          <input class="set-q ${typing === "name" ? "typing" : ""}" data-draft="name" placeholder="Name, such as Home Assistant" maxlength="24" autocomplete="off" ${ro} value="${esc(draft.name)}">
          <input class="set-q ${typing === "url" ? "typing" : ""}" data-draft="url" placeholder="homeassistant.local:8123" maxlength="300" autocomplete="off" autocapitalize="off" spellcheck="false" ${ro} value="${esc(draft.url)}">
          <div class="set-icons">${Object.entries(APP_ICONS).map(([k, svg]) => `<button type="button" class="${draft.icon === k ? "on" : ""}" data-icon="${k}" aria-label="${k}">${svg}</button>`).join("")}</div>
          <button class="set-btn primary" type="submit">Add</button></form>`}
        <div class="set-note">Sign in to the app on the board's screen; it stays signed in. Anyone at the screen can use it, so give it a user without
          admin rights. Some apps don't allow being shown this way.</div>
      </section>`;
    }

    root.addEventListener("submit", e => { e.preventDefault(); closeOsk(); e.target.matches(".set-addapp") ? addApp() : search(); });
    root.addEventListener("input", e => { const k = e.target.dataset.draft; if (k) draft[k] = e.target.value; });
    root.addEventListener("click", e => {
      const t = e.target;
      let el;
      if ((el = t.closest(".set-q"))) return openOsk(el);
      if ((el = t.closest("[data-icon]"))) { draft.icon = el.dataset.icon; return render(); }
      if ((el = t.closest("[data-return]"))) return save({ app_return: +el.dataset.return });
      if ((el = t.closest("[data-approtate]"))) {
        const a = appList().find(x => x.id === el.dataset.approtate);
        return changeApp(a.id, { rotate: !a.rotate }, a.rotate ? `${a.name} only shows when you swipe to it.` : `${a.name} comes round with the other pages.`);
      }
      if ((el = t.closest("[data-appup]"))) {
        const list = [...appList()], i = list.findIndex(a => a.id === el.dataset.appup);
        if (i > 0) { [list[i - 1], list[i]] = [list[i], list[i - 1]]; return save({ apps: list }); }
        return;
      }
      if ((el = t.closest("[data-appdel]"))) {
        const id = el.dataset.appdel;
        if (removing !== id) { removing = id; render(); setTimeout(() => { if (removing === id) { removing = null; render(); } }, 4000); return; }
        removing = null;
        return save({ apps: appList().filter(a => a.id !== id) }, "Removed.");
      }
      if ((el = t.closest("[data-nav]"))) { section = el.dataset.nav; closeOsk(); removing = null; render(); if (section === "check" || section === "computers") checkHealth(); return; }
      if ((el = t.closest("[data-pick]"))) {
        const r = results[+el.dataset.pick]; results = [];
        root.querySelector(".set-town").value = "";
        return save({ location: r }, `Location set to ${r.name}`);
      }
      if ((el = t.closest("[data-units]"))) return save({ units: el.dataset.units });
      if ((el = t.closest("[data-wxalerts]"))) return save({ weather_alerts: el.dataset.wxalerts });
      if ((el = t.closest("[data-saver]"))) return save({ screensaver_minutes: +el.dataset.saver });
      if ((el = t.closest("[data-night]"))) return save({ night_mode: el.dataset.night });
      if ((el = t.closest("[data-time]"))) {
        const [k, d] = el.dataset.time.split(":");
        return save({ [k]: shift(state.settings[k], +d) });
      }
      if ((el = t.closest("[data-needs]"))) return save({ alert_needs_you: el.dataset.needs === "1" });
      if ((el = t.closest("[data-finished]"))) return save({ alert_finished: +el.dataset.finished });
      if ((el = t.closest("[data-rotate]"))) {
        const p = el.dataset.rotate, cur = state.settings.rotate;
        const next = cur.includes(p) ? cur.filter(x => x !== p) : [...cur, p];
        if (!next.length) return note("At least one page has to stay in the rotation.");
        return save({ rotate: next });
      }
      if ((el = t.closest("[data-remote]"))) {
        const on = el.dataset.remote === "1";
        return save({ remote: on }, on ? "On. Open the address shown, and enter the PIN." : "Off.");
      }
      if (t.closest("[data-newpin]")) return save({ new_pin: true }, "New PIN made. The old one no longer works.");
      if ((el = t.closest("[data-update]"))) {
        const install = el.dataset.update === "install";
        action(install ? "api/update/install" : "api/update/check", {}, install ? "Downloading the update…" : "Checking GitHub…");
        return setTimeout(checkHealth, install ? 1500 : 4000);
      }
      if ((el = t.closest("[data-pair]"))) {
        if (el.dataset.pair === "1") return action("api/pair/start").then(() => { if (!state.local && state.pairing) watchPairing(); });
        clearInterval(pairPoll); pairPoll = null;
        return action("api/pair/stop");
      }
      if ((el = t.closest("[data-addr]"))) { pairAddr = el.dataset.addr; return renderComputers(); }
      if ((el = t.closest("[data-copy]"))) return copy(el.dataset.copy, el, "Copied. Paste it into Terminal on the computer.");
      if ((el = t.closest("[data-remove]"))) {
        const id = el.dataset.remove;
        if (removing !== id) { removing = id; renderComputers(); setTimeout(() => { if (removing === id) { removing = null; renderComputers(); } }, 4000); return; }
        removing = null;
        return action("api/machines/remove", { id }, "Removed. It can pair again at any time.");
      }
    });

    render();
    load().catch(e => { root.innerHTML = `<div class="set-card"><div class="set-quiet">${esc(e.message)}</div></div>`; if (e.status === 401) opts.onAuthFail?.(); });
    return {
      reload: load, checkHealth, closeOsk, renderChecks, render: () => render(),
      open(sec) { if (SECTIONS.some(([k]) => k === sec)) { section = sec; closeOsk(); render(); if (sec === "check" || sec === "computers") checkHealth(); } },
      setBoard(b) {   // the board passes its live state, so pairing and computers update at once
        if (!state) return;
        if (b.app && JSON.stringify(b.app) !== JSON.stringify(app)) { app = b.app; renderUpdate(); }
        const pairing = b.pairing || null, ms = b.machines || state.machines;
        const changed = JSON.stringify([pairing, ms]) !== JSON.stringify([state.pairing, state.machines]);
        state.pairing = pairing; state.machines = ms;
        if (changed) { if (pairing === null && section === "computers") checkHealth(); renderComputers(); }
      },
    };
  };
})();
