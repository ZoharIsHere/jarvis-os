# Gauntlet gestures

The camera is on only while setting `gauntlet_armed` is true and you are at the PC (Windows idle < 10 min).
Otherwise the device is released and the camera LED is off. Phone detection (`focus_mode`) runs inside the same
camera session, so it also needs `gauntlet_armed`.

| Gesture | How to do it | Event | Default action |
|---|---|---|---|
| Repulsor | Open palm to the camera for 0.6 s, then close to a fist | `repulsor` | Wake JARVIS (`wake {source: gesture}`) |
| Pinch + up/down | Pinch thumb and index, move vertically | `pinch_volume` | Volume +/- 2 % per step |
| Pinch + left/right | Pinch, move horizontally (axis locks on first move) | `pinch_seek` | Seek +/- 5 s per step |
| Two-finger swipe left/right | Index + middle extended, swipe sideways | `swipe_left` / `swipe_right` | Previous / next track |
| Two-finger swipe up | Index + middle extended, swipe up | `swipe_up` | Task View |
| Point and hold | Index finger only, held still 1 s | `point_hold` | Asks "what is this?" about the active window |
| Fist hold | Fist held 1 s | `fist_hold` | Play / pause |
| Snap (approx.) | Tap thumb to middle fingertip, then release quickly | `snap` | Dismiss HUD (`hud.dismiss`) |

Notes: poses are rotation- and size-invariant. A fist right after a repulsor never also triggers pause.
Every recognised gesture is published on the bus as `gesture {name, confidence}`.

## Phone focus detection
With `focus_mode` on, every 2 s an object detector (efficientdet-lite0, class "cell phone") checks the frame. A phone
in your hand for more than 20 s publishes `focus.violation` and a `toast` (repeats at most every 2 min).

## Editing gestures.yaml
File: `%APPDATA%\jarvis-os\gestures.yaml` (created on first run from `core/senses/gestures.default.yaml`). Saving it
hot-reloads within about 2 s; an invalid entry falls back to its default.

```yaml
params:
  mirror: true          # selfie view; set false if left/right are swapped
  swipe_dist: 0.22      # smaller = shorter swipe needed
gestures:
  swipe_left:
    enabled: true
    action: {type: tool, name: desktop_switch, args: {direction: left}}   # previous desktop instead of track
  fist_hold:
    enabled: false
  snap:
    cooldown_s: 2
    action: {type: publish, event: hud.dismiss}
```

Action types: `wake`; `tool` (`name`, `args`, optional `args_from_steps: {key, per_step}` for pinch);
`say` (`text`; `{window}` expands to the fenced active window title); `publish` (`event`, `data`).
Without the tool executor, gestures run SAFE tools only.
Gesture names: repulsor, pinch_volume, pinch_seek, swipe_left, swipe_right, swipe_up, point_hold, fist_hold, snap.

## Other user-editable files (same folder)
- `apps.yaml`: extra apps for `open_app`, e.g. `obsidian: "C:/Users/me/AppData/Local/Obsidian/Obsidian.exe"`.
  Shells (cmd, powershell, terminal, regedit...) are refused even if listed.
- `scripts.yaml`: commands for `run_allowlisted` (always asks for confirmation):
  `backup: {argv: ["python", "C:/Users/me/scripts/backup.py"]}` (argv list only, never a shell string).
