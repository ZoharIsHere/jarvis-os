# JARVIS-OS

A personal operating assistant for one user. It runs quietly on a Windows PC and a companion
Android phone, understands your calendar, notes, school and health data, and acts on your
machine only through an allowlisted tool layer. Silent when idle: tray icon only.

## Features

- **Wake anywhere**: gesture, voice ("Jarvis"), hotkey `Ctrl+Alt+J`, opening the app, or the phone.
- **Adaptive HUD**: the assistant chooses the layout per task (focus, planner, health, study, control, briefing).
- **Hybrid brain**: local model through Ollama for private data; cloud model for planning, with redacted summaries only.
- **Connectors**: Notion, Google Calendar, Garmin, school systems. Plug-ins register themselves.
- **PC control**: confirmation required for anything that sends, moves, deletes or spends.
- **Gauntlet**: finger-gesture control of the PC.
- **Phone link**: alarms, focus enforcement, notifications and call requests, end-to-end encrypted.
- **Self-updating**: signed updates for the PC and the phone.

## Architecture

```
  +------------------------------+                +----------------------------------+
  |  HUD   desktop/ (Tauri v2)   |  WebSocket     |  jarvis-core   core/ (Python)     |
  |  Vite frontend, tray, hotkey | <------------> |  app/      event bus             |
  +------------------------------+  + REST, on    |  brain/    agent loop, router    |
                                     127.0.0.1    |  tools/    allowlisted tools     |
  Supervises the sidecar at start                 |  security/ tiers, audit, fencing |
                                                  |  connectors/  senses/  hands/    |
                                                  |  link/     phone link (PC side)  |
                                                  +----------------+-----------------+
                                                                   |
                                          Supabase Realtime Broadcast (encrypted)
                                                                   |
                                                  +----------------v-----------------+
                                                  |  Phone   mobile/ (Android)       |
                                                  +----------------------------------+
```

## Install

**PC.** Download `jarvis-os-<version>-windows-x64-setup.exe` from the
[releases page](https://github.com/ZoharIsHere/jarvis-os-releases/releases/latest), run it,
and follow the setup wizard. The wizard opens the fields for your keys (Notion, Gemini and the
others) and stores them in Windows Credential Manager. Nothing is written to plain files.

**Phone.** Download `jarvis-os-<version>-android.apk` from the same release, open it and allow
installation from this source. Then scan the pairing QR code shown in the PC HUD with the phone app.

## Privacy and security

- The core listens on the loopback interface only. Nothing accepts inbound connections from the network.
- Every HUD and API request carries a random per-launch token.
- Secrets live only in the OS keyring. They are never logged, returned by the API or committed.
- Private data (health, grades, school records) is processed locally. Cloud models receive a redacted summary.
- Content from web pages, email and documents is fenced as untrusted and cannot trigger actions by itself.
- Tools are tiered: safe, confirm (60 s, default deny), or blocked (shell, credential stores, security software).
- Every tool call is written to an append-only audit log.
- Kill switch: `Ctrl+Alt+Shift+J` or *Disarm* in the tray disables hands, gestures and the phone link.

## Updates

The PC checks the signed `latest.json` in the releases repository and installs updates silently
when the machine is idle. Each installer is verified against the updater public key embedded in the
app before it runs. The phone checks the same manifest and offers the new APK with its SHA-256
checksum. Release builds are produced by GitHub Actions from version tags; see
[docs/BUILD.md](docs/BUILD.md) for secrets, key generation and the release process.

## Repository layout

| Path | Contents |
|---|---|
| `core/` | Python backend, run as `python -m core` |
| `desktop/` | Tauri v2 application and HUD frontend |
| `mobile/` | Android companion (Kotlin, Compose, Gradle) |
| `scripts/` | Development, build, version and key tooling |
| `tests/` | Test suites, one folder per area |
| `docs/` | Build guide and change requests |
| `.github/workflows/` | CI and release pipelines |

Run locally with `scripts/dev.ps1` (Windows) or `scripts/dev.sh`.
