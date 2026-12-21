// Runs in the board's own page: passes its list of apps to background.js, and the answer back.
if (window === top) addEventListener("message", async e => {
  if (e.source !== window || e.data?.board !== "allow") return;
  let r;
  try { r = await chrome.runtime.sendMessage({ type: "allow", origins: e.data.origins }); } catch (err) { r = { ok: false, error: String(err) }; }
  window.postMessage({ board: "allowed", ok: !!r?.ok, error: r?.error }, location.origin);
});
