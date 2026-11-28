// JARVIS Lemida keep-alive. Every 10 minutes, if enabled and between 07:00 and 01:00 local time:
//   GET  /my/                                   (reads sesskey from M.cfg; follows redirects)
//   POST /lib/ajax/service.php?sesskey=...      core_session_touch
// using the browser's own Lemida cookie (credentials: 'include'). No tabs, no cookies permission,
// no remote code, nothing is sent anywhere except lemida.biu.ac.il.
const ORIGIN = "https://lemida.biu.ac.il";
const ALARM = "keepalive";
const PERIOD_MIN = 10;

const inWindow = (d = new Date()) => d.getHours() >= 7 || d.getHours() < 1;

async function setStatus(s) {
  await chrome.storage.local.set({ status: { ...s, at: Date.now() } });
  await chrome.action.setBadgeBackgroundColor({ color: "#ff4d5e" });
  await chrome.action.setBadgeText({ text: s.state === "expired" ? "!" : "" });
}

async function ping() {
  const { enabled = true } = await chrome.storage.local.get("enabled");
  if (!enabled) return;
  if (!inWindow()) return setStatus({ state: "sleeping" });
  try {
    const my = await fetch(`${ORIGIN}/my/`, { credentials: "include", cache: "no-store" });
    if (new URL(my.url).pathname.startsWith("/login/")) return setStatus({ state: "expired" });
    const m = /"sesskey"\s*:\s*"([A-Za-z0-9]{6,32})"/.exec(await my.text());
    if (!m) return setStatus({ state: "expired" });
    const r = await fetch(`${ORIGIN}/lib/ajax/service.php?sesskey=${m[1]}&info=core_session_touch`, {
      method: "POST", credentials: "include", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify([{ index: 0, methodname: "core_session_touch", args: {} }]),
    });
    const body = await r.json().catch(() => null);
    const err = Array.isArray(body) && body[0] && body[0].error ? body[0].exception?.errorcode || "error" : null;
    if (new URL(r.url).pathname.startsWith("/login/") || err === "servicerequireslogin") return setStatus({ state: "expired" });
    // A rejected touch (other error) still refreshed the session via the /my/ page load above.
    return setStatus({ state: "alive", note: err || undefined });
  } catch (e) {
    return setStatus({ state: "offline" });
  }
}

async function schedule() {
  const { enabled = true } = await chrome.storage.local.get("enabled");
  if (!enabled) return chrome.alarms.clear(ALARM);
  const existing = await chrome.alarms.get(ALARM);
  if (!existing) chrome.alarms.create(ALARM, { delayInMinutes: 1, periodInMinutes: PERIOD_MIN });
}

chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(schedule);
chrome.alarms.onAlarm.addListener((a) => { if (a.name === ALARM) ping(); });
chrome.storage.onChanged.addListener((c) => { if (c.enabled) schedule().then(() => c.enabled.newValue && ping()); });
schedule();
