# JARVIS on your phone

The Android app is an extension of the PC. It wakes you up, nudges you when you drift during a focus block, places calls on request, and lets you talk to JARVIS from anywhere. It talks to the PC through an end-to-end encrypted relay (Supabase Realtime Broadcast, free tier). The relay only ever sees ciphertext.

## What you do (about two minutes)

1. Download `jarvis.apk` from the latest release of `ZoharIsHere/jarvis-os-releases` on the phone and open it. Allow "install unknown apps" for your browser when asked.
2. Open JARVIS. It walks you through permissions one at a time: notifications, full-screen alerts (so the alarm shows over the lock screen), microphone, phone calls (optional), usage access (so it can see which app is in front during focus blocks), unrestricted battery (so Android does not kill it overnight), and two optional ones (overlay, install updates). Tap Grant, flip the switch, come back.
3. On the PC open JARVIS, Settings, Phone. A QR code appears (the PC serves it at `GET /link/pair`). On the phone the pairing screen opens the camera. Point it at the QR. You can also paste the `jarvis://pair?...` link.
4. Done. The status line on the phone shows LINKED, and a small silent notification keeps the connection alive. Updates arrive as a notification and install from the home screen.

To pair a new phone or rotate the key: PC Settings, Phone, Unpair, then scan again.

## What it does

- Wake-up: every evening at 21:00 the PC works out tomorrow's alarm (first calendar event or school lesson minus `wake_buffer_min`, default 75 min, never later than `latest_wake`, default 08:30 on school days) and sets it on the phone. The alarm rings on the alarm stream with rising volume, vibration, and JARVIS reading out the time. It is dismissed only by sliding, not tapping. If you do not unlock the phone within 10 minutes of dismissing, it rings again, up to three times.
- Focus: during a focus block (calendar, or the `focus_mode` setting) TikTok, Instagram, YouTube, Snapchat and similar in the foreground for more than 3 minutes triggers a nudge on the phone, then a toast on the PC.
- Calls: JARVIS can ask the phone to call someone. A full-screen card shows name, number and reason. Nothing is dialled until you slide "Slide to call".
- Reminders: calendar events are announced 10 minutes before.
- Talk: hold the reactor on the home screen and speak (English or Hebrew). Replies appear on screen and are spoken when the screen is on.

## Privacy

The pair key lives in the Android Keystore (EncryptedSharedPreferences) and in the PC credential manager. Only the foreground app's package name, battery, screen state and last unlock time leave the phone, and only while the screen is on.

## For the developer

- Fill `core/link/defaults.json` with `SUPABASE_URL` and `SUPABASE_ANON_KEY` (a Supabase project with Realtime enabled; Broadcast needs no tables). They are embedded in the pairing QR, so the phone needs no configuration.
- Channel name: first 32 hex chars of sha256(pair_key). PC sends broadcast event `to_phone`, the phone sends `to_pc`.
- Envelope: `{"n": b64(24-byte nonce), "c": b64(secretbox)}`, plaintext `{"type","data","ts","id"}`, `ts` is unix epoch seconds, ids are unique, 120 s window, replay cache on both sides.
- Extra fields beyond the contract: `alarm.set` carries `id` (wake alarms use `wake-YYYY-MM-DD`; a re-send replaces it), `call.request` carries `id` and `call.result` echoes it, `status` also has `charging`.
- Build: `cd mobile && ./gradlew assembleRelease` (JDK 17, Android SDK 35). Pass `-PversionCode=N -PversionName=x.y.z`. Signing reads `ANDROID_KEYSTORE_PATH`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`. Unit tests: `./gradlew testDebugUnitTest`.
- PC tests: `.venv-link/bin/python -m pytest tests/link -o asyncio_mode=auto`.
