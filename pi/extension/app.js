// Runs in the apps the board shows (and frames inside them), and nowhere else. It tells the board
// about swipes that start at the edge of the screen, touches (so the board knows someone is there)
// and text boxes, and types what the board's on-screen keyboard sends. It reads nothing else.
(() => {
  const chain = location.ancestorOrigins, board = chain[chain.length - 1];
  if (window === top || !/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(board || "")) return;
  const EDGE = 36, FAR = 80;   // px: where a swipe has to start, and how far it has to go
  const tell = (what, more) => top.postMessage({ board: what, ...more }, board);

  tell("hello");

  // ---------- swipes ----------
  // A tap at the edge still reaches the app. Only once it's clearly a swipe does the app stop getting it.
  let from = null, taken = false, told = 0;
  const at = t => parent === top ? { x: t.clientX, y: t.clientY, w: innerWidth, h: innerHeight }
    : { x: t.screenX, y: t.screenY, w: screen.width, h: screen.height };
  const moved = t => { const p = at(t); return from.edge === "left" ? p.x - from.x : from.edge === "right" ? from.x - p.x : from.y - p.y; };
  const drift = t => { const p = at(t); return Math.abs(from.edge === "bottom" ? p.x - from.x : p.y - from.y); };
  const keep = e => { if (e.cancelable) e.preventDefault(); e.stopImmediatePropagation(); };   // the app doesn't get this one
  function down(t) {
    if (Date.now() - told > 1000) { told = Date.now(); tell("touch"); }
    from = null; taken = false;
    if (!t) return;   // more than one finger
    const p = at(t);
    const edge = p.x <= EDGE ? "left" : p.x >= p.w - EDGE ? "right" : p.y >= p.h - EDGE ? "bottom" : null;
    if (edge) from = { ...p, edge };
  }
  function move(e, t) {
    if (!from) return;
    const far = moved(t), off = drift(t);
    if (!taken && off > 12 && off > far) { from = null; return; }   // scrolling, or the other way
    if (far > 8) taken = true;
    if (taken) keep(e);
  }
  function up(e, t) {   // true if it was a swipe
    const swipe = from && taken, edge = from?.edge, far = swipe ? moved(t) : 0;
    from = null; taken = false;
    if (!swipe) return false;
    keep(e);
    if (far >= FAR) tell("swipe", { edge });
    return true;
  }
  const opts = { capture: true, passive: false };
  addEventListener("touchstart", e => down(e.touches.length === 1 && e.touches[0]), { capture: true, passive: true });
  addEventListener("touchmove", e => move(e, e.touches[0]), opts);
  addEventListener("touchend", e => up(e, e.changedTouches[0]), opts);
  addEventListener("touchcancel", () => { from = null; taken = false; }, true);
  // Raspberry Pi OS can pass a touchscreen on as a mouse ("mouse emulation"), so dragging does the same.
  let eatClick = false;
  addEventListener("mousedown", e => { if (e.button === 0) down(e); }, true);
  addEventListener("mousemove", e => { if (e.buttons & 1) move(e, e); else from = null; }, true);
  addEventListener("mouseup", e => { move(e, e); if (up(e, e)) { eatClick = true; setTimeout(() => eatClick = false, 50); } }, true);
  addEventListener("click", e => { if (eatClick) { eatClick = false; keep(e); } }, true);
  // The app's scrollbar is at the edge too. It keeps the moves of a mouse, so mouseup looks at how far it
  // went. It can keep all of a finger's touch, but a finger scrolls by dragging and needs no scrollbar.
  let noBars = null;
  function finger(on) {
    if (on === !!noBars) return;
    noBars?.remove(); noBars = null;
    if (!on) return;
    noBars = document.createElement("style");
    noBars.textContent = "* { scrollbar-width: none !important; }";
    document.documentElement.append(noBars);
  }
  addEventListener("pointerdown", e => finger(e.pointerType === "touch"), true);
  for (const what of ["selectstart", "dragstart"]) addEventListener(what, e => { if (from) e.preventDefault(); }, true);

  // ---------- typing ----------
  let field = null;
  const NOT_TEXT = /^(button|submit|reset|checkbox|radio|range|color|file|image|hidden|date|time|datetime-local|month|week)$/;
  const isText = el => el instanceof Element && !el.readOnly && !el.disabled
    && (el.localName === "textarea" || el.isContentEditable || (el.localName === "input" && !NOT_TEXT.test(el.type)));
  const active = () => { let a = document.activeElement; while (a?.shadowRoot?.activeElement) a = a.shadowRoot.activeElement; return a; };
  addEventListener("focusin", e => {
    const el = e.composedPath()[0];
    if (isText(el)) { field = el; tell("typing", { on: true }); }
  }, true);
  addEventListener("focusout", () => setTimeout(() => {
    if (field && active() !== field && !isText(active())) { field = null; tell("typing", { on: false }); }
  }, 50), true);
  addEventListener("keydown", e => { if (e.isTrusted) tell("typing", { on: false }); }, true);   // there's a real keyboard
  addEventListener("resize", () => field?.scrollIntoView({ block: "center" }));

  addEventListener("message", e => {
    if (e.source !== top || e.origin !== board) return;
    const { board: what, key, touch } = e.data || {};
    if (what === "ping") { finger(!!touch); return tell("hello"); }
    if (what !== "key" || !field?.isConnected) return;
    e.stopImmediatePropagation();
    if (active() !== field) field.focus();
    if (key === "back") document.execCommand("delete");
    else if (key === "clear") { document.execCommand("selectAll"); document.execCommand("delete"); }
    else if (key === "go") {
      const enter = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, composed: true, cancelable: true };
      const go = field.dispatchEvent(new KeyboardEvent("keydown", enter));
      field.dispatchEvent(new KeyboardEvent("keyup", enter));
      if (go && field.localName === "input" && field.form) field.form.requestSubmit();
    } else if (typeof key === "string" && key.length === 1) document.execCommand("insertText", false, key);
  }, true);
})();
