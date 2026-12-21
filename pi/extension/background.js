// The board sends the addresses of the apps you added; for those alone, let the board embed them.
// X-Frame-Options is removed from an app's answers only when the board or the app itself asked.
// Session rules: they're gone when Chromium closes, and the board sends the list each time it loads.
const BOARD = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/;

async function allow(origins) {
  const rules = [];
  for (const o of origins.slice(0, 20)) {
    let u;
    try { u = new URL(o); } catch { continue; }
    if (!/^https?:$/.test(u.protocol)) continue;
    rules.push({
      id: rules.length + 1,
      action: { type: "modifyHeaders", responseHeaders: [{ header: "x-frame-options", operation: "remove" }] },
      condition: {
        urlFilter: `|${u.origin}/`, initiatorDomains: ["127.0.0.1", "localhost", u.hostname],
        resourceTypes: ["sub_frame", "xmlhttprequest", "other"],   // an app's service worker fetches its pages as the last two
      },
    });
  }
  const old = await chrome.declarativeNetRequest.getSessionRules();
  await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: old.map(r => r.id), addRules: rules });
  return rules.length;
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (m?.type !== "allow" || sender.frameId !== 0 || !BOARD.test(sender.origin || "") || !Array.isArray(m.origins)) return;
  allow(m.origins).then(n => reply({ ok: true, n }), e => reply({ ok: false, error: String(e) }));
  return true;   // the answer comes later
});
