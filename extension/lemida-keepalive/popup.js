const $ = (id) => document.getElementById(id);
const LABEL = { alive: "Session alive", expired: "Session expired", offline: "Offline", sleeping: "Resting (01:00–07:00)" };

async function render() {
  const { enabled = true, status } = await chrome.storage.local.get(["enabled", "status"]);
  $("toggle").checked = enabled;
  const alarm = await chrome.alarms.get("keepalive");
  let cls = "off", text = "Paused", next = "";
  if (enabled) {
    const s = status?.state;
    cls = s || "alive";
    text = s ? LABEL[s] : "Starting…";
    if (s === "expired") next = "Open Lemida and sign in again";
    else if (alarm) {
      const m = Math.max(1, Math.ceil((alarm.scheduledTime - Date.now()) / 60000));
      next = `${s === "alive" ? "Session alive \u00b7 " : ""}next ping in ${m}m`;
    }
  }
  document.body.className = cls;
  $("state").textContent = text;
  $("next").textContent = next;
}

$("toggle").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ enabled: e.target.checked });
  setTimeout(render, 300);
});
chrome.storage.onChanged.addListener(render);
render();
setInterval(render, 15000);
