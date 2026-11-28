# JARVIS Lemida Keep-Alive (Chrome, Manifest V3)

Keeps your own browser's Lemida (Bar-Ilan Moodle) session from timing out while you work. It is separate from
the JARVIS app, which keeps its own session alive on its own.

## Install
1. Download `jarvis-lemida-keepalive.zip` from the release and unzip it (or use this folder).
2. Open `chrome://extensions`, switch on **Developer mode**.
3. Click **Load unpacked** and pick the unzipped folder (dragging the zip onto the page also works in recent Chrome).
4. Sign in to Lemida normally. The popup shows "Session alive · next ping in Xm" and has an on/off toggle.

## What it does
Every 10 minutes, between 07:00 and 01:00 local time, the service worker fetches `https://lemida.biu.ac.il/my/`
with your normal Lemida cookie, reads the page's `sesskey` and calls the Moodle AJAX method `core_session_touch`.
If Lemida bounces to the login page the badge turns to `!` and the popup says "Session expired". It never nags.

## Permissions (minimal)
- `host_permissions`: `https://lemida.biu.ac.il/*` only.
- `alarms`: the 10-minute timer.
- `storage`: remembers the toggle and the last result locally (nothing leaves the browser).
- No `cookies`, no `tabs`, no remote code, no analytics. The extension never reads or copies your cookie; the browser
  attaches it (`credentials: "include"`).

## Honest status
The `sesskey` parsing and the `/lib/ajax/service.php` call are written from Moodle's documented behaviour and have
**not been verified against the live Bar-Ilan site**. If the touch call fails, the `/my/` page load itself still
counts as activity for Moodle's session timeout, but whether Lemida's sessions also have an absolute (non-idle)
lifetime is unknown; this add-on cannot extend an absolute limit.

## Icons
`icons/*.png` are generated from SVG: `cd tools && npm i && npm run icons` (uses `@resvg/resvg-js`). Committed, so CI needs no build.
