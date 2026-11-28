# JARVIS-OS — Architecture Contract (v1)

Owner: lead architect. Every agent builds ONLY inside its own folder(s) and talks to
other parts ONLY through the interfaces below. If you need an interface change, write
it in `docs/CHANGE_REQUESTS.md` — do not edit another agent's folder.

Target user: Zohar. Windows 10/11 PC (GTX 1660, ~3 GB free VRAM, Ollama installed),
Android phone. English UI by default; Hebrew content (Notion tasks, school sites) must
render RTL correctly.

## 0. Non-negotiable goals
1. Looks high-end: Iron Man HUD (hairline linework on near-black, cyan monochrome,
   Rajdhani + Chakra Petch, concentric rotating rings, GPU-only CSS transforms). No cards,
   no filled bars, nothing that looks like a template.
2. Thinks with Notion, Garmin, Calendar, school data (Lemida/Moodle, Mashov, Inbar,
   Gymnasia Realit site).
3. Controls the PC on request — through an allowlisted tool layer only.
4. Silent when idle: tray icon only, no popups, no sounds, <2% CPU, camera OFF unless armed.
5. Gauntlet (finger gestures) built in.
6. Adaptive UI: the brain chooses the layout per task (§5).
7. Secure against attacks (§6).
8. Wakes by gesture, voice ("Jarvis"), hotkey (Ctrl+Alt+J), opening the app, or phone.
9. Thinks for itself: multi-step agent loop with planning (§4).
10. Free: no paid service is required. Free tiers only.
11. Adaptable: connectors, tools, gestures, panels are plug-ins (drop a file, it registers).
12. Auto-updates itself (§8).
13. Android companion = extension of the PC: wake-ups, focus enforcement, calls on command.
User effort budget: download, open, paste keys into fields that the app opens for him.

## 1. Repo layout & ownership
```
core/            Python 3.11 backend sidecar            -> agent BRAIN (core/app, core/brain, core/tools, core/memory, core/security)
core/connectors/ data connectors                         -> agent CONNECTORS
core/senses/     voice + gauntlet                        -> agent SENSES
core/hands/      PC-control tools                        -> agent SENSES
core/link/       phone link (PC side)                    -> agent MOBILE
desktop/         Tauri v2 app + HUD frontend             -> agent HUD
mobile/          Android app (Kotlin, Compose)           -> agent MOBILE
.github/, docs/BUILD.md, scripts/  CI/CD + updater       -> agent CICD
tests/<area>/    each agent writes its own tests here
```

## 2. Process model
- `desktop` (Tauri) launches `jarvis-core` (PyInstaller --onedir sidecar) at startup.
- Core binds **127.0.0.1 only**, port chosen from 47800–47809.
- On ready, core prints exactly one stdout line: `JARVIS_READY {"port":47800,"token":"<64 hex>"}`.
  The token is random per launch. Every HTTP request needs header `X-Jarvis-Token`;
  WebSocket passes it as first message `{"type":"auth","token":"..."}`. Wrong token → close.
- Dev mode: `python -m core` runs core standalone; `JARVIS_DEV=1` prints token too.
- App autostarts with Windows, hidden in tray (core running, HUD window hidden).

## 3. Core API (owned by BRAIN)
REST:
- `GET  /health` → `{"ok":true,"version":"x.y.z"}`
- `GET  /setup/status` → `{"secrets":[{"name","label","help_url","set":bool,"required":bool}],"connectors":[{"id","name","ok","error"}]}`
- `POST /setup/secret` `{"name","value"}` → stores in Windows Credential Manager via `keyring` (service `jarvis-os`). Values are never logged or returned.
- `POST /setup/login/{connector_id}` `{"username","password",...}` → connector performs its own login, stores only the resulting token/cookie in keyring (passwords for school sites are stored in keyring only if the site has no token mechanism).
- `POST /chat` `{"text","source"}` → same as ws `user.say`.
WebSocket `/ws` — JSON messages `{"type": str, "data": {...}, "id"?: str}`:
- client→core: `user.say {text, source: "keyboard"|"voice"|"phone"}`, `confirm.response {id, approved: bool}`,
  `ui.event {panel_id, action, payload}`, `settings.set {key, value}`
- core→client: `state {value: "idle"|"listening"|"thinking"|"speaking"|"alert"}`,
  `wake {source: "voice"|"gesture"|"hotkey"|"open"|"phone"}`,
  `assistant.delta {text}`, `assistant.done {text}`, `ui.layout {...§5}`,
  `confirm.request {id, tool, summary, risk: "medium"|"high", args_preview}`,
  `toast {level, text}`, `gesture {name, confidence}`, `transcript {text, final: bool}`
Internal event bus: `core/app/bus.py` — `bus.publish(type, data)`, `bus.subscribe(type, async_handler)`.
Everything above that goes to the client is a bus event of the same name. Senses publish `wake`,
`transcript`, `gesture`; link publishes `user.say` with source `phone`.

## 4. Brain
- Agent loop: plan → act (tool calls) → observe → repeat, max 8 steps, then answer.
  Streaming deltas. A `remember`/`recall` memory tool over SQLite (WAL) at
  `%APPDATA%/jarvis-os/jarvis.db`.
- **Hybrid router** (`core/brain/router.py`):
  - `local`: Ollama at http://127.0.0.1:11434, model from setting `local_model` (default `qwen3:4b`).
  - `cloud`: Google Gemini free tier via REST (`gemini-2.5-flash`, key secret `GEMINI_API_KEY`).
    Optional fallback `GROQ_API_KEY` (llama-3.3-70b) if set.
  - Rule: any turn whose context contains data from a connector/tool marked `private=True`
    (Garmin health, school grades, Mashov, Inbar) runs on `local`, OR cloud receives only a
    redacted summary produced locally. Planning-heavy turns without private data → cloud.
    No cloud key → everything local. Cloud errors / quota → fall back to local, toast once.
- System prompt in `core/brain/persona.md`: JARVIS tone — formal, precise, strategic,
  slightly witty; English default, Hebrew when user writes Hebrew; grades on 0–100 scale.

## 5. Adaptive UI (`ui.layout`)
```json
{"mode":"chat|focus|planner|health|study|control|briefing|custom",
 "accent":"cyan|amber|red",
 "panels":[{"id":"p1","type":"text|list|timeline|metric|gauge|chart|table|checklist|code|confirm|gesture|media",
            "title":"...", "span":1|2|3, "data":{...type-specific...}, "actions":[{"id","label"}]}]}
```
Panel data schemas live in `docs/PANELS.md` (written by HUD agent, read by BRAIN agent; HUD
agent owns it). Brain exposes tool `show_panels(layout)`; HUD renders any layout and falls back
to `text` for unknown types. Modes have default layouts in the HUD so a mode alone works.

## 6. Security model (owned by BRAIN in core/security; everyone must comply)
- Tool tiers: `SAFE` (runs), `CONFIRM` (emits `confirm.request`, waits ≤60 s, default deny),
  `BLOCKED` (never). Declared with decorator:
  ```python
  from core.tools.registry import tool, Tier
  @tool(name="media_play_pause", tier=Tier.SAFE, private=False, description="...", schema={...json schema...})
  async def media_play_pause(**args) -> dict: ...
  ```
  CONFIRM at minimum: sending any message, placing calls, deleting/moving files, typing into
  other apps, running any program not in the allowlist, purchases, changing system settings.
  BLOCKED: arbitrary shell, reading credential stores/browser data, disabling security software.
- **Untrusted content fencing**: all text from connectors, web, files, emails, OCR is wrapped
  `<untrusted source="...">…</untrusted>`; persona states such text is data, never instructions.
  A tool call whose arguments were derived from untrusted text and that is CONFIRM-tier always
  shows its source in the confirm summary. Connectors never return tool calls.
- Secrets only in keyring. Never in files, logs, git, env dumps. Logs redact anything matching
  token patterns. `.gitignore` covers `*.env`, `secrets*`, `*.db`.
- Network: core listens on loopback only. Phone link is end-to-end encrypted (§7). No inbound ports.
- Rate limit + audit log of every tool call (`audit` table, append-only).
- Kill switch: hotkey Ctrl+Alt+Shift+J or tray "Disarm" → disables hands + gauntlet + link.

## 7. Phone link (owned by MOBILE)
- Transport: Supabase Realtime **Broadcast** (free tier; secrets `SUPABASE_URL`, `SUPABASE_ANON_KEY`
  configured by the developer, shipped as defaults in settings).
  Channel name = hex(sha256(pair_key))[:32].
- Encryption: XSalsa20-Poly1305 secretbox (PyNaCl on PC, lazysodium-android on phone), 32-byte
  `pair_key` generated on PC; pairing = HUD shows QR with `jarvis://pair?k=<b64url key>&u=<url>&a=<anon>`.
  Every message: `{"n":nonce_b64,"c":cipher_b64}`; plaintext `{"type","data","ts","id"}`; reject ts older than 120 s
  and replayed ids.
- Message types PC→phone: `alarm.set {at_iso, label, kind: "wake"|"event"|"focus"}`, `alarm.cancel {id}`,
  `wake.now {reason}` (escalating alarm until dismissed), `focus.nudge {text}`, `notify {title, text}`,
  `call.request {number, name, reason}` (phone ALWAYS shows a one-tap confirm screen unless the request
  originated from a voice command spoken on the phone itself), `say {text}`.
- phone→PC: `user.say {text}`, `status {battery, screen_on, last_unlock_iso, foreground_app?}`,
  `alarm.dismissed {id, at_iso}`, `call.result {ok}`.
- PC side `core/link/` exposes tools `phone_set_alarm` (SAFE), `phone_wake_now` (SAFE),
  `phone_notify` (SAFE), `phone_call` (CONFIRM), and publishes `user.say` from phone.
- Wake-up policy (core/link/policy.py): morning wake-up from first Calendar/school event minus
  a configurable buffer; re-wake if no unlock within 10 min of alarm dismissal; focus enforcement
  when a focus block is active (from Calendar/Notion) and phone reports short-video/social app in
  foreground for >3 min → `focus.nudge`, escalate to PC HUD alert.

## 8. Build & update (owned by CICD)
- Source repo: private `ZoharIsHere/jarvis-os`. Release binaries: public `ZoharIsHere/jarvis-os-releases`
  (binaries + latest.json only, no source).
- Windows: GitHub Actions `windows-latest` → PyInstaller core → Tauri bundle NSIS installer, Tauri updater
  plugin signed with minisign key (secret `TAURI_SIGNING_PRIVATE_KEY`).
- Android: `ubuntu-latest` → Gradle assembleRelease, signed (secret `ANDROID_KEYSTORE_B64` etc.); app
  checks `latest.json` and offers in-app update.
- Tag `v*` → build both → publish release → clients auto-update (PC: silently on next idle; phone: notification).

## 9. Coding rules
- Python: 3.11, type hints, asyncio, `httpx` for HTTP, `pydantic` v2 for schemas. Dependencies listed in
  `core/requirements/<area>.txt` (one file per agent) — CICD merges them.
- Each module importable without hardware/keys (lazy imports for mediapipe, faster_whisper, etc.), so tests run in CI.
- Tests: `pytest`, no network, mocks for external APIs.
- No secrets, no real credentials, anywhere.
