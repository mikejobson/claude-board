// Settings for Claude Board, shared by the board's Settings page (on the Pi's
// touchscreen) and settings.html (from a phone or computer, with the PIN).
//
//   BoardSettings(root, { pin: () => "123456" | null, osk: true|false, onChange: settings => {}, extraChecks: () => [rows] })
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const PAGE_NAMES = { home: "Home", usage: "Usage", status: "Status", news: "News", weather: "Weather" };
  const SAVER_NAMES = { 0: "Off", 15: "15 min", 30: "30 min", 60: "1 hour", 120: "2 hours" };

  function ago(sec) {
    if (sec == null) return "never";
    const m = Math.round(sec / 60);
    if (m < 1) return "just now";
    if (m < 60) return m + " min ago";
    const h = Math.round(m / 60);
    return h < 48 ? h + " h ago" : Math.round(h / 24) + " days ago";
  }

  window.BoardSettings = function (root, opts = {}) {
    let state = null, results = [], searching = false, message = "", health = null;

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
    async function save(change, note) {
      try {
        const out = await api("api/settings", change);
        state = { ...state, ...out };
        message = note || "Saved";
        opts.onChange?.(state.settings);
      } catch (e) { message = e.message; }
      render();
      clearTimeout(save.t); save.t = setTimeout(() => { message = ""; render(); }, 4000);
    }
    async function checkHealth() {
      try { health = await api("api/health"); } catch (e) { health = { error: e.message }; }
      renderChecks();
    }
    async function search() {
      const q = root.querySelector(".set-q").value.trim();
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
    function render() {
      if (!state) { root.innerHTML = `<div class="set-card"><div class="set-quiet">Loading settings…</div></div>`; return; }
      const s = state.settings, q = root.querySelector(".set-q")?.value || "";
      const host = state.host || {};
      const url = `http://${host.mdns}:${host.port}/settings`;
      root.innerHTML = `
      <section class="set-card set-loc">
        <span class="set-label">Weather location</span>
        <div class="set-place"><b>${esc(s.location.name)}</b><span>${esc(s.location.detail || `${s.location.lat}, ${s.location.lon}`)}</span></div>
        <form class="set-search"><input class="set-q" placeholder="Search for a town or city" autocomplete="off" ${opts.osk ? "readonly inputmode=\"none\"" : ""} value="${esc(q)}">
          <button class="set-btn primary" type="submit">${searching ? "…" : "Search"}</button></form>
        <div class="set-results">${results.map((r, i) => `<button class="set-result" data-pick="${i}"><b>${esc(r.name)}</b><span>${esc(r.detail)}</span></button>`).join("")}</div>
        <div class="set-msg">${esc(message)}</div>
        <span class="set-label">Units</span>
        <div class="set-seg">${[["metric", "°C · km/h"], ["imperial", "°F · mph"]].map(([v, t]) =>
          `<button class="${s.units === v ? "on" : ""}" data-units="${v}">${t}</button>`).join("")}</div>
      </section>
      <section class="set-card set-display">
        <span class="set-label">Screensaver after</span>
        <div class="set-seg">${(state.saver_choices || [0, 15, 30, 60, 120]).map(m =>
          `<button class="${s.screensaver_minutes === m ? "on" : ""}" data-saver="${m}">${SAVER_NAMES[m] || m + " min"}</button>`).join("")}</div>
        <div class="set-note">Starts when nobody has touched the screen and Claude Code isn't running.</div>
        <span class="set-label">Pages that rotate</span>
        <div class="set-chips">${(state.pages || Object.keys(PAGE_NAMES)).map(p =>
          `<button class="${s.rotate.includes(p) ? "on" : ""}" data-rotate="${p}">${PAGE_NAMES[p] || p}</button>`).join("")}</div>
        <span class="set-label">Change settings from your phone or computer</span>
        <div class="set-remote">
          <button class="set-toggle ${s.remote ? "on" : ""}" data-remote="${s.remote ? 0 : 1}" aria-label="Allow"><i></i></button>
          <div>${s.remote
            ? `Open <b>${esc(url)}</b>${host.ip ? ` or <b>http://${esc(host.ip)}:${host.port}/settings</b>` : ""}`
            : "Off. Turn on to use this page from another device on your network."}</div>
        </div>
        ${s.remote && state.pin ? `<div class="set-pin"><span>PIN</span><b>${esc(state.pin)}</b><button class="set-btn" data-newpin>New PIN</button></div>` : ""}
      </section>
      <section class="set-card set-check">
        <span class="set-label">Connection check</span>
        <div class="set-rows"></div>
      </section>`;
      renderChecks();
    }

    function renderChecks() {
      const box = root.querySelector(".set-rows"); if (!box) return;
      const h = health;
      if (!h) { box.innerHTML = `<div class="set-quiet">Checking…</div>`; return; }
      if (h.error) { box.innerHTML = `<div class="set-quiet">${esc(h.error)}</div>`; return; }
      const age = t => t ? h.now - t : null;
      const target = `${h.user}@${h.host?.mdns || "this-pi.local"}`;
      const rows = [];
      const ua = age(h.usage_at);
      rows.push(ua == null ? ["bad", "Usage from your Mac", "Nothing received yet.", `On your Mac, in the claude-board folder, run <code>./install.sh ${esc(target)}</code>`]
        : ua < 300 ? ["ok", "Usage from your Mac", `Last upload ${ago(ua)}.`]
        : ["warn", "Usage from your Mac", `Last upload ${ago(ua)}.`, ua < 86400
          ? "Uploads pause while the Mac sleeps and resume when it wakes."
          : `Is the Mac on? If it is, check <code>~/.claude-board/collect.log</code> on it, or run <code>./install.sh ${esc(target)}</code> again.`]);
      const pa = age(h.plan_at);
      rows.push(pa == null ? ["bad", "Plan limits", "Not reported yet.", "They come from Claude Code's status line: use Claude Code once. If they still don't appear, run the installer again (it sets up the status line)."]
        : pa < 6 * 3600 ? ["ok", "Plan limits", `Reported ${ago(pa)}.`]
        : ["warn", "Plan limits", `Last reported ${ago(pa)}.`, "They update whenever you use Claude Code."]);
      rows.push(h.weather_error && !h.weather_at ? ["bad", "Weather", "Can't reach Open-Meteo.", esc(h.weather_error)]
        : h.weather_error ? ["warn", "Weather", `Last update ${ago(age(h.weather_at))}; the latest attempt failed.`, esc(h.weather_error)]
        : h.weather_at ? ["ok", "Weather", `Updated ${ago(age(h.weather_at))}.`] : ["warn", "Weather", "Fetching…"]);
      const ne = h.news_errors || [];
      rows.push(!h.news_at ? ["warn", "News", "Fetching…"]
        : ne.length ? ["warn", "News", "Some sources failed.", esc(ne.join("; "))]
        : ["ok", "News", `Updated ${ago(age(h.news_at))}.`]);
      rows.push(...(opts.extraChecks?.() || []));
      box.innerHTML = rows.map(([st, name, text, fix]) => `<div class="set-row ${st}"><i></i><div><b>${name}</b><span>${text}</span>${fix ? `<small>${fix}</small>` : ""}</div></div>`).join("");
    }

    // ---------- on-screen keyboard (the Pi has no other) ----------
    let osk = null;
    function openOsk() {
      if (!opts.osk || osk) return;
      const rows = ["1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm-,"];
      osk = document.createElement("div");
      osk.className = "osk";
      osk.innerHTML = rows.map(r => `<div>${[...r].map(k => `<button data-k="${esc(k)}">${esc(k)}</button>`).join("")}${r[0] === "z" ? `<button class="wide" data-k="back">⌫</button>` : ""}</div>`).join("")
        + `<div><button class="wide" data-k="clear">Clear</button><button class="space" data-k=" ">space</button><button class="wide primary" data-k="go">Search</button><button class="wide" data-k="close">Hide</button></div>`;
      document.body.appendChild(osk);
      osk.addEventListener("click", e => {
        const k = e.target.closest("[data-k]")?.dataset.k; if (!k) return;
        e.stopPropagation();
        const input = root.querySelector(".set-q"); if (!input) return;
        if (k === "back") input.value = input.value.slice(0, -1);
        else if (k === "clear") input.value = "";
        else if (k === "close") closeOsk();
        else if (k === "go") { closeOsk(); search(); }
        else input.value = (input.value + (input.value ? k : k.toUpperCase())).slice(0, 60);
        opts.onActivity?.();
      });
    }
    function closeOsk() { osk?.remove(); osk = null; }

    root.addEventListener("submit", e => { e.preventDefault(); closeOsk(); search(); });
    root.addEventListener("click", e => {
      const t = e.target;
      let el;
      if (t.closest(".set-q")) return openOsk();
      if ((el = t.closest("[data-pick]"))) {
        const r = results[+el.dataset.pick]; results = [];
        root.querySelector(".set-q").value = "";
        return save({ location: r }, `Location set to ${r.name}`);
      }
      if ((el = t.closest("[data-units]"))) return save({ units: el.dataset.units });
      if ((el = t.closest("[data-saver]"))) return save({ screensaver_minutes: +el.dataset.saver });
      if ((el = t.closest("[data-rotate]"))) {
        const p = el.dataset.rotate, cur = state.settings.rotate;
        const next = cur.includes(p) ? cur.filter(x => x !== p) : [...cur, p];
        if (!next.length) { message = "At least one page has to stay in the rotation."; return render(); }
        return save({ rotate: next });
      }
      if ((el = t.closest("[data-remote]"))) {
        const on = el.dataset.remote === "1";
        return save({ remote: on }, on ? "On. The board restarts its server to listen on the network…" : "Off. The board restarts its server…")
          .then(() => setTimeout(load, 5000));
      }
      if (t.closest("[data-newpin]")) return save({ new_pin: true }, "New PIN made. The old one no longer works.");
    });

    render();
    load().catch(e => { root.innerHTML = `<div class="set-card"><div class="set-quiet">${esc(e.message)}</div></div>`; if (e.status === 401) opts.onAuthFail?.(); });
    return { reload: load, checkHealth, closeOsk, renderChecks };
  };
})();
