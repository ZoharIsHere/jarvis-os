// Tiny mock of the JARVIS core API (CONTRACT §3) so the HUD can be previewed in a browser.
// Usage: node mock-core.mjs   (port 47800, token "mock-token")
// Extra: POST /__mock/emit {type,data}  pushes an event to every connected HUD (used by screenshots.mjs).
import http from "node:http";
import { WebSocketServer } from "ws";

const PORT = Number(process.env.PORT || 47800), TOKEN = "mock-token";
const secrets = [
  { name: "GEMINI_API_KEY", label: "Gemini API key", help_url: "https://aistudio.google.com/app/apikey", set: false, required: true },
  { name: "NOTION_TOKEN", label: "Notion integration token", help_url: "https://www.notion.so/profile/integrations", set: false, required: true },
  { name: "GROQ_API_KEY", label: "Groq API key (fallback)", help_url: "https://console.groq.com/keys", set: false, required: false },
];
const connectors = [
  { id: "notion", name: "Notion", ok: false, error: "token missing" },
  { id: "garmin", name: "Garmin Connect", ok: false, error: null, kind: "login" },
  { id: "mashov", name: "Mashov", ok: true, error: null, kind: "login" },
  { id: "calendar", name: "Google Calendar", ok: true, error: null },
];
if (process.env.MOCK_SETUP === "done") secrets.forEach((s) => (s.set = true));
const settings = { local_model: "qwen3:4b", voice_enabled: true, gauntlet_armed: false, wake_word_enabled: true };

const clients = new Set();
const send = (ws, type, data = {}) => ws.readyState === 1 && ws.send(JSON.stringify({ type, data }));
const bcast = (type, data) => clients.forEach((c) => send(c, type, data));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const L = {
  planner: () => ({ mode: "planner", accent: "cyan", panels: [
    { id: "day", type: "timeline", title: "Today · Sat 28 Nov", span: 1, data: { start: "07:00", end: "22:00", now: "11:20", events: [
      { start: "08:00", end: "09:30", title: "Intro to CS · lecture", location: "Gilman 301", kind: "" },
      { start: "10:00", end: "10:45", title: "Run · 6 km easy", kind: "focus" },
      { start: "11:30", end: "13:00", title: "Linear Algebra · tirgul", location: "Bar-Ilan", kind: "" },
      { start: "14:00", end: "16:00", title: "Deep work · Jarvis HUD", kind: "focus" },
      { start: "17:30", end: "18:30", title: "Math tutoring · Noam", kind: "warn" },
      { start: "20:00", end: "21:30", title: "Date night · Hilla", kind: "" } ] } },
    { id: "next", type: "metric", title: "Next event", span: 1, data: { value: "11:30", label: "Linear Algebra · tirgul", delta: "in 10 min", trend: "flat", sub: "Gilman 301 · bring problem set 5" } },
    { id: "due", type: "list", title: "Deadlines", span: 1, data: { items: [
      { label: "Calculus HW 6", value: "Mon", tag: "due", state: "warn" },
      { label: "Discrete Math quiz", value: "Wed", detail: "Chapters 4–6" },
      { label: "Unit 81 · Gamma prep set", value: "Fri" } ] } },
    { id: "tasks", type: "checklist", title: "Tasks", span: 2, data: { items: [
      { id: "t1", label: "Finish Linear Algebra problem set 5", done: false, due: "TODAY" , late: true },
      { id: "t2", label: "לשלוח תשובה לפרופ' וישנה לגבי הרישום", done: false, due: "TODAY" },
      { id: "t3", label: "Review HTB machine notes", done: true },
      { id: "t4", label: "Prep tutoring session · eigenvalues", done: false, due: "17:00" } ] } },
  ] }),
  health: () => ({ mode: "health", accent: "cyan", panels: [
    { id: "sleep", type: "gauge", title: "Sleep score", span: 1, data: { value: 82, max: 100, label: "7h 41m", unit: "score", thresholds: [{ upto: 50, level: "alert" }, { upto: 70, level: "warn" }, { upto: 100, level: "ok" }] } },
    { id: "bb", type: "gauge", title: "Body battery", span: 1, data: { value: 38, label: "low · rest advised", unit: "%", thresholds: [{ upto: 30, level: "alert" }, { upto: 50, level: "warn" }, { upto: 100, level: "ok" }] } },
    { id: "rhr", type: "metric", title: "Resting HR", span: 1, data: { value: 54, unit: "bpm", label: "7-day avg 56", delta: "2 below baseline", trend: "down" } },
    { id: "trend", type: "chart", title: "HRV · 7 days", span: 2, data: { x_labels: ["M", "T", "W", "T", "F", "S", "S"], series: [{ name: "HRV ms", points: [62, 58, 66, 71, 64, 69, 74] }, { name: "Stress", points: [38, 44, 31, 29, 40, 33, 27] }], target: 60 } },
    { id: "steps", type: "gauge", title: "Steps", span: 1, data: { value: 6400, min: 0, max: 10000, unit: "steps", target: 8000 } },
  ] }),
  study: () => ({ mode: "study", accent: "cyan", panels: [
    { id: "g", type: "table", title: "Grades · 0–100", span: 2, data: { columns: [{ key: "c", label: "Course" }, { key: "w", label: "Weight", align: "right" }, { key: "g", label: "Grade", align: "right" }], rows: [{ c: "Intro to CS", w: "6", g: 94 }, { c: "Linear Algebra 1", w: "5", g: 88 }, { c: "Calculus 1", w: "5", g: 91 }, { c: "Discrete Math", w: "4", g: 86 }] } },
    { id: "avg", type: "gauge", title: "Weighted average", span: 1, data: { value: 90, unit: "of 100" } },
    { id: "work", type: "checklist", title: "Assignments", span: 2, data: { items: [{ id: "a", label: "Calculus HW 6", done: false, due: "MON" }, { id: "b", label: "Intro to CS · assignment 4", done: true }] } },
    { id: "ex", type: "list", title: "Exams", span: 1, data: { items: [{ label: "Discrete Math · moed A", value: "12 Jan" }, { label: "Calculus · moed A", value: "19 Jan" }] } },
  ] }),
  control: () => ({ mode: "control", accent: "cyan", panels: [
    { id: "gs", type: "gesture", title: "Gauntlet", span: 1, data: { armed: true, mappings: [{ gesture: "FIST", label: "Lock PC" }, { gesture: "PEACE", label: "Play / pause" }, { gesture: "PINCH", label: "Mute" }, { gesture: "SWIPE_L", label: "Prev track" }] } },
    { id: "cap", type: "list", title: "Armed capabilities", span: 1, data: { items: [{ label: "Media keys", tag: "safe" }, { label: "Open allowlisted apps", tag: "safe" }, { label: "Type into other apps", tag: "confirm", state: "warn" }, { label: "Phone call", tag: "confirm", state: "warn" }] } },
    { id: "log", type: "code", title: "Audit tail", span: 1, data: { code: "11:18:02 media_play_pause   SAFE  ok\n11:19:40 open_app notion    SAFE  ok\n11:20:11 type_text          CONFIRM denied", language: "log" } },
  ] }),
  briefing: () => ({ mode: "briefing", accent: "cyan", panels: [
    { id: "s", type: "text", title: "Morning briefing", span: 2, data: { markdown: "## Good morning, Zohar\nThree lectures today and a clear afternoon. **Sleep was solid (82)**, but body battery is low, so keep the run easy.\n\n- Calculus HW 6 due Monday\n- Tutoring with Noam at 17:30\n- Gamma prep set due Friday" } },
    { id: "n", type: "metric", title: "First event", span: 1, data: { value: "08:00", label: "Intro to CS", sub: "Wake-up alarm set 06:50" } },
  ] }),
  focus: () => ({ mode: "focus", accent: "amber", panels: [
    { id: "t", type: "metric", title: "Focus block", span: 1, data: { value: "42:10", label: "Deep work · remaining", state: "warn" } },
    { id: "gg", type: "gauge", title: "Block progress", span: 1, data: { value: 65, unit: "%" } },
    { id: "tg", type: "checklist", title: "Targets", span: 2, data: { items: [{ id: "x", label: "Panel renderer polish", done: true }, { id: "y", label: "Setup wizard", done: false }] } },
  ] }),
};

const server = http.createServer(async (req, res) => {
  const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "X-Jarvis-Token, Content-Type", "Access-Control-Allow-Methods": "GET,POST,OPTIONS" };
  if (req.method === "OPTIONS") { res.writeHead(204, cors); return res.end(); }
  const url = new URL(req.url, "http://x");
  let body = ""; for await (const c of req) body += c;
  const j = (code, o) => { res.writeHead(code, { "Content-Type": "application/json", ...cors }); res.end(JSON.stringify(o)); };
  if (url.pathname === "/__mock/emit" && req.method === "POST") { const m = JSON.parse(body || "{}"); bcast(m.type, m.data); return j(200, { ok: true, clients: clients.size }); }
  if (req.headers["x-jarvis-token"] !== TOKEN) return j(401, { error: "bad token" });
  const data = body ? JSON.parse(body) : {};
  if (url.pathname === "/health") return j(200, { ok: true, version: "0.1.0-mock" });
  if (url.pathname === "/settings") return j(200, settings);
  if (url.pathname === "/setup/status") return j(200, { secrets, connectors });
  if (url.pathname === "/setup/secret") { const s = secrets.find((x) => x.name === data.name); if (!s) return j(404, {}); s.set = true; return j(200, { ok: true }); }
  if (url.pathname.startsWith("/setup/login/")) { const c = connectors.find((x) => x.id === url.pathname.split("/").pop()); if (!c) return j(404, {}); c.ok = true; c.error = null; return j(200, { ok: true }); }
  if (url.pathname === "/link/pair") return j(200, { fingerprint: "a1b2c3d4", uri: "jarvis://pair?k=mockMockMockMockMockMockMockMockMockMockMock0&u=https%3A%2F%2Fexample.supabase.co&a=mockAnonKeyMockAnonKeyMockAnonKey" });
  if (url.pathname === "/chat") { talk(data.text || ""); return j(200, { ok: true }); }
  return j(404, { error: "not found" });
});

async function talk(text) {
  const t = text.toLowerCase();
  bcast("state", { value: "thinking" }); await sleep(1100);
  if (/confirm|delete|send/.test(t)) {
    bcast("confirm.request", { id: "c1", tool: "files_delete", summary: "Delete 3 files from Downloads/old-installers?", risk: "high", args_preview: { path: "C:\\Users\\Zohar\\Downloads\\old-installers", count: 3, recycle_bin: true } });
    return;
  }
  const mode = /plan|schedule|day/.test(t) ? "planner" : /health|sleep/.test(t) ? "health" : /grade|study/.test(t) ? "study" : null;
  const reply = mode ? "Laid out your " + mode + " view, sir. I have kept the afternoon clear for deep work." : "Good morning, Zohar. **Three lectures today**, tutoring at 17:30. I would suggest an easy run before the tirgul; body battery is a touch low.";
  bcast("state", { value: "speaking" });
  if (mode) bcast("ui.layout", L[mode]());
  for (const w of reply.split(/(?<= )/)) { bcast("assistant.delta", { text: w }); await sleep(45); }
  bcast("assistant.done", { text: reply }); bcast("state", { value: "idle" });
}

const wss = new WebSocketServer({ server, path: "/ws" });
wss.on("connection", (ws) => {
  let authed = false;
  ws.on("message", (raw) => {
    let m; try { m = JSON.parse(String(raw)); } catch { return; }
    if (!authed) { if (m.type === "auth" && m.token === TOKEN) { authed = true; clients.add(ws); send(ws, "state", { value: "idle" }); } else ws.close(); return; }
    if (m.type === "user.say") talk(m.data.text);
    if (m.type === "confirm.response") { bcast("toast", { level: m.data.approved ? "info" : "warn", text: m.data.approved ? "Approved: executing." : "Denied. Nothing was changed." }); bcast("state", { value: "idle" }); }
    if (m.type === "ui.event" && m.data.action === "mode.request" && L[m.data.payload.mode]) bcast("ui.layout", L[m.data.payload.mode]());
    if (m.type === "ui.event" && m.data.action === "mode.request" && m.data.payload.mode === "chat") bcast("ui.layout", { mode: "chat", panels: [] });
  });
  ws.on("close", () => clients.delete(ws));
});
server.listen(PORT, "127.0.0.1", () => console.log(`mock core on 127.0.0.1:${PORT}  token=${TOKEN}`));
