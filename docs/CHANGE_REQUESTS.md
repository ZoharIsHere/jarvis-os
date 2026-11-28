# Interface change requests


## MOBILE -> BRAIN
- core/link/service.py exposes a FastAPI `APIRouter` named `router` (GET /link/pair -> {"uri","configured"}, POST /link/unpair).
  Please mount any `router` attribute found in plugin modules (include it under the token-authenticated app).
- Please call `await core.link.service.start()` / `stop()` on startup/shutdown and on Kill switch ("Disarm") call `stop()`.
- Settings read by link (via `core.app.settings.get_setting(key)` if it exists, else env `JARVIS_SETTING_<KEY>`):
  `wake_buffer_min` (75), `latest_wake` ("08:30"), `focus_mode`, `event_reminders`.
- BRAIN/LEAD: fill `core/link/defaults.json` (`SUPABASE_URL`, `SUPABASE_ANON_KEY`) before release.

## MOBILE -> CONNECTORS
- link reads `CONNECTORS["calendar"].snapshot()` and `["mashov"].snapshot()`; it extracts timed items from lists under keys like
  events/upcoming/today/tomorrow/lessons/timetable/schedule with fields start|start_iso|start_time|datetime (ISO) or `date`+`HH:MM`.
  Please include ISO start times in snapshots. Optional `core.connectors.calendar.calendar_focus_blocks_now()` (sync or async,
  truthy when a focus block is active) is used for focus enforcement.

## BRAIN (core) — additive conventions, no breaking changes
1. Extra client-bound bus event `settings.changed {key,value}` is forwarded to the HUD (e.g. `armed`). HUD may ignore unknown types.
2. Kill switch: HUD/tray/hotkey should send ws `settings.set {key:"armed", value:false}` (re-arm with `true`). The model's `set_setting` tool can never change `armed`. Tools tagged `hands`, `gauntlet` or `link` refuse while disarmed, so HANDS/MOBILE must put those tags on their `@tool`s.
3. Optional Connector attributes read via getattr (no base.py change needed): `always_refresh: bool` (refresh even when the app is idle; for scheduled policies such as wake-up) and `keywords: list[str]` (words that make the brain include this connector's snapshot).
4. Optional module-level `SECRETS: list[SecretSpec]` in any plugin module (senses/link/hands) is merged into `/setup/status` and accepted by `POST /setup/secret`. Only declared secret names are writable.
5. Senses/link modules: `async def start()/stop()` are called by the core (30 s / 10 s timeouts, errors isolated). Publish `wake`, `transcript`, `gesture` on the bus; link publishes `user.say` with source `phone`.
6. `/setup/status` additionally returns `plugins {loaded, errors}`, `brain {local_model, cloud, armed}` and per-secret `kind`. Connector modules that fail to import appear in `connectors` with `ok:false`.
7. Bus note for everyone: `Bus.publish` spawns one task per handler, so ordering between different events is not guaranteed for handlers that await before acting.

## From SENSES
- New bus events published by senses: `focus.violation {}` (escalate to phone/HUD) and `hud.dismiss {}` (HUD: hide on snap gesture).
- Settings read by senses via `core.memory.settings.get_setting` (defaults in `core/senses/_util.py`): `voice_enabled`, `voice_tts`,
  `voice_language`, `whisper_model`, `piper_voice`, `wake_threshold`, `wake_model_path`, `voice_barge_in`, `gauntlet_armed`,
  `focus_mode`, `hands_enabled`. Kill switch = `hands_enabled=false` + `gauntlet_armed=false` (hands tools then return "hands are disarmed").
  BRAIN: please publish `settings.set {key,value}` on the bus when a setting changes so senses react immediately (also polled every 2 s).
- Gestures call `core.tools.executor.run_tool(name, args, source="gesture")` if present; otherwise only SAFE tools run directly.
- Extra SAFE hands tools beyond the contract list: `media_seek`, `volume_adjust`, `task_view`, `desktop_switch`.
- `clipboard_get`, `window_list`, `get_active_window`, `run_allowlisted` results carry `"untrusted": true`; BRAIN should fence them.

## From HUD agent
1. CORS: the HUD webview (origins `tauri://localhost`, `http://tauri.localhost`, dev `http://127.0.0.1:5173`) calls core REST directly. Core must answer preflight and send `Access-Control-Allow-Origin` for those origins with `Access-Control-Allow-Headers: X-Jarvis-Token, Content-Type`.
2. `GET /settings` -> `{"local_model","voice_enabled","gauntlet_armed","wake_word_enabled"}` and optional ws event `settings {...}` (HUD tolerates 404; falls back to localStorage). `settings.set` keys used: `local_model`, `voice_enabled`, `gauntlet_armed`, `wake_word_enabled`, and `armed` (false = kill switch: hands + gauntlet + link off; sent by tray Disarm and Ctrl+Alt+Shift+J).
3. `GET /link/pair` -> `{"uri":"jarvis://pair?..."}` (404 until MOBILE ships it).
4. HUD sends `ui.event` with `panel_id:"_system"`: `wake {source:"hotkey"|"open"}`, `mode.request {mode}` (user picked a mode tab; brain may answer with a populated `ui.layout`), `hud.ready {}` (ws connected).
5. Optional connector fields in `/setup/status`: `kind:"login"` and `fields:[{name,label,secret?}]` to get a login form; otherwise username/password.
6. CICD: sidecar is PyInstaller onedir. `externalBin` only copies the exe; ship the `_internal` folder beside it (e.g. `bundle.resources` mapping into the install dir). Replace `__TAURI_PUBKEY__` in `desktop/src-tauri/tauri.conf.json`; updater is disabled at runtime while the placeholder remains. `desktop/src-tauri/binaries/` holds empty placeholders locally.

---
## INTEGRATION RESOLUTIONS (status of every request above)

MOBILE -> BRAIN
- DONE `router` mounting: core/app/server.py mounts any APIRouter found in plug-in modules behind the token check (/link/pair, /link/unpair).
- DONE start()/stop(): called for senses and link; Kill switch stops core.senses.gauntlet and core.link.service, re-arm restarts them.
- DONE settings: core/app/settings.py and core/memory/settings.py provide get_setting (reads the live DB; env fallback stays in link).
- RESOLVED defaults.json: Supabase URL/anon key still to be filled by the developer before release; /link/pair reports configured:false until then.

MOBILE -> CONNECTORS
- DONE snapshot shapes: policy reads real calendar (`next_7_days`) and mashov (`timetable_today`, now with ISO `start` from a default bell schedule) snapshots; fixtures updated.
- DONE `calendar_focus_blocks_now`: link now reads its `{ok, active}` dict correctly (a failed call no longer counts as active).

BRAIN (core)
- DONE 1-6: settings.changed forwarded; armed kill switch; always_refresh/keywords; plug-in SECRETS; start/stop; /setup/status plugins/brain/kind.
- DONE 7: ordering caveat noted; kill switch writes the DB before publishing, so the executor never races.

From SENSES
- DONE focus.violation and hud.dismiss: hud.dismiss is forwarded to the HUD, which hides to tray; senses read `focus_mode`.
- DONE settings: core publishes `settings.set {key,value,applied:true}` and `settings.changed` on every change (ws, model tool, kill switch); senses live overrides react at once.
- DONE kill switch: armed=false writes hands_enabled=false and gauntlet_armed=false, stops the camera supervisor; re-arm restores hands only.
- DONE gestures: `core.tools.executor.run_tool(name, args, source)` now exists and routes through the live executor (tiers, kill switch, audit).
- DONE untrusted flags: all tool results are fenced already; results flagged `"untrusted": true` are fenced even for trusted names. Window titles in gesture `say` use the shared fence().

From HUD
- DONE 1 CORS: tauri://localhost, http(s)://tauri.localhost; http://localhost:5173 and 127.0.0.1:5173 only when JARVIS_DEV=1. Token still required.
- DONE 2 GET /settings plus ws `settings` event. HUD keys map to senses keys at the boundary (voice_enabled -> voice_tts, wake_word_enabled -> voice_enabled).
- DONE 3 /link/pair returns {uri, configured}.
- DONE 4 `_system` events: wake -> bus `wake`; mode.request remembered for reconnect; hud.ready -> settings push.
- DONE 5 login forms: /setup/status connectors carry kind:"login" and fields (mashov: semel/year/username/password); HUD no longer shows paste boxes for login-kind secrets.
- DONE 6 Tauri: bundle.resources maps binaries/_internal into the install dir; createUpdaterArtifacts already true. `__TAURI_PUBKEY__` is still injected by CI.
- DONE panels: show_panels description carries the docs/PANELS.md data schemas; persona.md points to it.


---
## CONNECTORS (Lemida SSO) - additive, implemented
1. `SecretSpec.kind` gains the value `"sso"`: interactive browser sign-in. `POST /setup/login/{id}` accepts `{"mode":"sso"}` and
   the connector's `login()` may now return a dict; `{"open_window": url}` is merged into the JSON reply. The Tauri shell
   command `open_sso_window(url, connector_id)` opens a dedicated webview, harvests only the connector's session cookie
   (Rust cookie API, HttpOnly included) and POSTs `{"mode":"cookie","cookie":"..."}` to the same endpoint itself.
   `/setup/status` connector rows carry `kind:"sso"`; `/setup/secret` refuses sso-kind secret names (they only come via login).
2. Optional connector method `async keepalive() -> dict` is called every 10 min by `core/app/scheduler.py` (independent of the
   idle window; the connector applies its own time window). A returned `{"notify": <toast payload>}` is published as a `toast`.
   Toast payloads may carry `action: {"type":"sso","connector":id}`; the HUD makes such toasts clickable (opens the SSO window).
3. HUD: `sso-result {connector, ok}` Tauri event after the window finishes; the setup wizard shows "Sign in with Microsoft" for sso connectors.
