# Morning Brief — contract (v1)

Owner: lead architect. Every agent that touches the brief builds against this file only.
If you need a change, write it in `docs/CHANGE_REQUESTS.md`; do not change this file.

The brief is a personal morning newsletter ("התדריך", JARVIS DAILY BRIEF), read on the phone
over coffee, also shown in the PC HUD. Visual spec: the Round 9 design (phone and PC
mockups, copied to `docs/brief-design/`). All visible content is Hebrew (RTL) except Latin
readouts (dates, times, tags, units).

## 1. Flow

```
 19:45 + 20:45 + on core start + on demand   06:30 (phone, PC may be off)
 ┌──────────────── PC core ────────────────┐   ┌──────────── phone ────────────┐
 │ core/briefing/compiler.py               │   │ fetch drop → decrypt          │
 │  ← connector snapshots (local only)     │   │ add screen time (UsageStats)  │
 │  ← core/briefing/news.py (RSS + Gemini) │   │ render newsletter             │
 │  → Brief JSON (schema §2)               │   │ ticks → link brief.check      │
 │  → store latest in SQLite (HUD)         │   └───────────────────────────────┘
 │  → encrypt with pair_key → brief_put()  │──── Supabase RPC (ciphertext only)
 │  → link brief.ready {issue}             │
 └─────────────────────────────────────────┘
```

- Private data (school, grades, Garmin, mail) never leaves the PC unencrypted and never goes to a
  cloud model. Only public news text goes to Gemini (free tier); without a key, the local model writes it.
- Missing data never breaks the brief: each section is built independently; a failing source is
  skipped and listed in `hidden`. Empty sections are omitted (empty list or null) and the client hides them.

## 2. Brief JSON (v1)

All strings Hebrew unless noted. No slashes and no markdown emphasis inside Hebrew strings.
Times `HH:MM` 24h, Israel local time. Dates ISO 8601 with offset.

```jsonc
{
  "v": 1,
  "issue": 112,                         // increments per new brief day
  "generated_at": "2026-12-04T01:30:12+02:00",
  "school_synced_at": "2026-12-04T01:29:50+02:00",   // null if school sources failed
  "name": "זהר",
  "read_minutes": 4,
  "opening": "לילה סביר: 6 שעות ו-52 דקות ...",       // JARVIS voice, 2–4 sentences, written locally

  "lead": {                             // "הדבר האחד של היום" — the single most urgent item, or null
    "title": "תרגיל 4 במבוא למדמ\"ח",
    "due_iso": "2026-12-06T23:59:00+02:00",           // nullable
    "due_label": "DUE SUN 23:59",                     // Latin readout
    "progress": {"done": 4, "total": 6},              // nullable
    "context": "...", "why": "...",
    "action": {"label": "לפתוח בלמדה", "url": "https://..."},  // nullable
    "source": "lemida"
  },

  "replies": [ {"id": "gmail:abc", "from": "דפנה גד", "summary": "...", "when_label": "אתמול ב-16:40",
                "source": "gmail|lemida|inbar", "action": {"label": "לענות במייל", "url": "https://..."}} ],

  "today": [ {"start": "09:30", "end": "10:15", "title": "ריצה, 5 ק\"מ", "detail": "13°, בהיר"} ],
  "dial": { "sleep": {"start": "00:20", "end": "07:12"},          // nullable parts
            "daylight": {"sunrise": "06:24", "sunset": "16:37"} },

  "school": [ {"id": "inbar:linalg-1", "kind": "grade|change|test|assignment|announcement",
               "title": "...", "detail": "...", "source": "inbar|lemida|mashov|realit",
               "grade": 92,               // 0–100, only for kind=grade; client hides until tapped
               "due_iso": null} ],

  "checklist": [ {"id": "notion:<page_id>", "kind": "habit|task", "label": "...", "done": false} ],

  "body": { "sleep_minutes": 412, "sleep_score": 78, "sleep_target_minutes": 480,
            "body_battery": 74,
            "weather": {"now_c": 13, "max_c": 21, "summary": "בהיר"},
            "screen_limit_minutes": 240 },          // screen time itself is added by the phone

  "world": [ {
      "id": "cyber-2026-12-04", "field": "cyber|ai|math|chess|htb|projects|research",
      "tag": "CYBER",                             // Latin
      "title": "...", "why": "...",               // why: nullable, tied to the user's interests
      "briefing": { "title": "השבוע בסייבר", "summary": "3–5 sentences",
                    "points": ["2–3 items, one tied to the user"], "basis": "סיכום של 7 כתבות מהיממה האחרונה" },
      "article": {
          "title": "...", "dek": "...", "minutes": 4, "by": "נכתב על ידי JARVIS מתוך 7 מקורות",
          "tldr": ["exactly 3"],
          "blocks": [ ["p", "paragraph"], ["h", "subheading"], ["q", "pull quote"],
                      ["steps", "caption", ["step 1", "step 2"]],
                      ["bars", "caption", [["label", 8, "~8GB", false], ["label", 3, "~3GB", true]], false] ],
                      // bars: [label, value, display, accent]; last element = log scale
          "you": "what this means for the user, 2–4 sentences",
          "sources": [ {"title": "...", "url": "https://..."} ]      // real feed links
      }
  } ],

  "hidden": ["mitgaysim"],               // sources skipped because empty or failing (footer line)
  "next_issue_label": "05.12 · 06:30"
}
```

Article length: 400–600 words of `p` text, 2–4 `h`, exactly one `q`, at most one figure.
Figures only with real numbers from the sources (never invented).

## 3. Interfaces

### Core (BRIEF agent, `core/briefing/`)
- `async def build_brief(now) -> dict` (schema §2, validated with pydantic models in `core/briefing/schema.py`).
- Scheduled per §5.1 (evening build 19:45, rebuild 20:45, at core start when no brief exists for the coming morning), and on demand.
- Stores the latest brief in SQLite table `brief(issue INTEGER PRIMARY KEY, generated_at TEXT, json TEXT)`.
- REST: `GET /brief/latest` → brief JSON (404 if none); `POST /brief/rebuild` → `{ok}`.
  WS event `brief.ready {issue}`.
- Delivery: encrypt `{"type":"brief","data":<brief>,"ts":<unix>,"id":<uuid>}` with the existing
  link `pair_key` secretbox (core/link/crypto.py), then call RPC `brief_put` (§4). Then link message `brief.ready {issue}`.
- Tool `brief_rebuild` (SAFE) for the brain.

### News (NEWS agent, `core/briefing/news.py`)
- `async def build_world(now, interests) -> list[dict]` → `world` items (§2). RSS feeds per field, no keys.
  Feed text is untrusted: fenced, never followed as instructions. Gemini (`GEMINI_API_KEY`) via
  core/brain/router cloud path with JSON output; local model fallback; on total failure return [].
- `interests` = setting `brief_interests` (non-private profile text: fields followed, hardware, current goals).

### Link messages (MOBILE + BRIEF)
- PC→phone: `brief.ready {issue}`.
- phone→PC: `brief.check {item_id, done}`. The tap on the phone is the user's confirmation, so the
  core marks the Notion item done/undone without an extra confirm.request; it is still audited.

### Phone (MOBILE agent)
- Drop id: `channel = hex(sha256("brief:" + pair_key_bytes))[:40]`.
- On app open, on `brief.ready`, and by a 06:30 WorkManager job: `brief_get(channel)` → decrypt with pair_key
  (ignore the 120 s ts rule for drops; reject if `generated_at` is older than 48 h → show stale notice).
- Adds `screen_minutes_yesterday` from UsageStatsManager (permission requested once, with an explanation).
- 06:30 notification "התדריך מוכן" opens the brief.

### HUD (HUD agent)
- `briefing` mode renders the full newsletter from `GET /brief/latest`, including both read-more levels.

## 4. Supabase (lead)

`supabase/migrations/20261204_brief_drop.sql` creates table `brief_drop(channel text pk, env jsonb, updated_at)`
with RLS enabled and no table policies, plus SECURITY DEFINER RPCs callable by `anon`:
`brief_put(p_channel text, p_env jsonb)` (upsert, size limit 512 KB) and `brief_get(p_channel text) → jsonb`.
Only ciphertext is stored; the channel id is unguessable (160 bits).
Call via `POST {SUPABASE_URL}/rest/v1/rpc/brief_put` with headers `apikey` and `Authorization: Bearer <anon>`.

## 5. Evening build + morning refresh (v2, Dec 2026)

The PC is usually off between ~21:00 and the morning. So the PC builds everything that is not time-sensitive in
the evening, and the phone refreshes the time-sensitive parts at 06:30 on its own.

### 5.1 PC: evening build (BRIEF/PC agent)
- Schedule: build at setting `brief_build_time` (default `19:45`), again at `brief_rebuild_time` (default
  `20:45`) if the PC is still on, and on startup when no brief exists for the coming morning. Manual
  `POST /brief/rebuild` and the `brief_rebuild` tool still work at any time. Builds after 15:00 target the
  next calendar day; builds before 15:00 target the same day (PC switched on in the morning).
- New brief fields (schema stays `v: 1`, fields are additive):
  - `for_date` "YYYY-MM-DD": the morning this issue is for. `today[]`, `dial`, weather, `due_label`s,
    countdowns and the school horizon are computed against `for_date` 07:00 local, not the build time.
  - `refreshed_at` null, `refresh_status` {} (filled by the phone, §5.3).
  - `opening` must NOT contain sleep or weather (they are stale at build time). It still greets and
    covers the lead/day. The phone prepends the sleep+weather sentence (§5.3).
  - `body.sleep_*` / `body.body_battery` stay as the PC knows them (last night's), the phone overwrites them.
  - `refresh` (inside the encrypted brief): what the phone needs to refresh without the PC, no secrets:
    ```json
    {"realit": {"base": "https://realit.shahaf.site/", "cls": "28", "skip": ["מתמטיקה"],
                "teachers": {"פיזיקה": "תבל רמי"}},
     "weather": {"lat": 31.973, "lon": 34.7925, "tz": "Asia/Jerusalem"},
     "calendar": true, "gmail": true, "garmin": true}
    ```
    (`calendar`/`gmail`/`garmin` are true only when the PC has those connectors set up.)
- Item ids stay stable across PC builds and phone refreshes (ticks are keyed by id).

### 5.2 Credentials to the phone (PC sends, phone stores)
- Link message PC→phone `creds.sync {v:1, hash, garmin?: {oauth1: {...}, oauth2: {...}}, gmail?: {address,
  app_password}, calendar?: {ics: [urls]}}`. Sent over the existing E2E link (never in the Supabase drop,
  never logged), after each evening build and on link connect, until the phone answers `creds.ack {hash}`
  with the same hash. `hash` = sha256 of the canonical JSON of the payload without `hash`.
- Garmin tokens are the garth token files from `<data dir>/garmin/` (oauth1_token.json, oauth2_token.json).
- Phone stores the payload with EncryptedFile/Android Keystore (same as the pair key), replaces it on a new
  hash, and deletes it on unpair. The PC audits `creds.sync sent` (without values).

### 5.3 Phone: 06:30 refresh (MOBILE agent)
Runs in the 06:30 worker after `brief_get` (and on app open if `refreshed_at` is older than 2 h and it is
after 05:00). Each source is independent: on failure keep the PC's values and record the error in
`refresh_status[source] = "ok" | "<short error>"`. Network only to the hosts named here.
- realit: GET `{base}?cls={cls}&tab=changes` and `&tab=exams`; parse `li.ChangesInfo`
  ("DD.MM.YYYY, <b>subject</b> שיעור N ... בקבוצה של T"); apply skip/teachers exactly like
  core/connectors/realit.py `keep_exam`; replace `school[]` items with `source == "realit"` and
  `kind in (change, test)`; ids `realit:` + the same stable id rule as the PC (port `U.stable_id`).
- weather: Open-Meteo `api.open-meteo.com/v1/forecast` (same params as core/connectors/weather.py) → `body.weather`.
- calendar: fetch the ICS urls, events of `for_date` (recurring expanded, Asia/Jerusalem) → replace `today[]`
  entries with `source == "calendar"`.
- gmail: IMAP imap.gmail.com:993 with the app password, same "needs reply" rule as core/connectors/gmail.py
  → replace `replies[]` items with `source == "gmail"` (keep lemida replies).
- garmin: refresh OAuth2 from OAuth1 when expired (as garth does), then last night's sleep and body battery
  (same endpoints as the garminconnect calls in core/connectors/garmin.py) → `body.sleep_*`, `body.body_battery`.
- Then prepend to `opening` the sentence the PC's `template_opening` uses for sleep and weather, set
  `refreshed_at`, cache, notify. If nothing could be refreshed, the brief still shows, with the PC's data.

#### Phone implementation notes (mobile/app/src/main/java/com/zohar/jarvis/brief/)
- `creds.sync`: `CredsSync.verify` recomputes the hash with a Python-exact canonical JSON (`CanonicalJson`); on a
  match the payload goes to its own EncryptedSharedPreferences file (`jarvis_creds`), replaced only on a new hash,
  and `creds.ack {hash}` is sent (also for a known hash). A mismatch gets no ack. Unpair clears the file.
- `BriefRefresh` runs the sources in the order weather, garmin, realit, calendar, gmail. Sources whose `refresh`
  flag is false are skipped; a missing `refresh.realit`/`refresh.weather` records `not configured`, a true flag
  without phone credentials records `no credentials on the phone`. `refreshed_at` is set only when at least one
  source succeeded. The sleep and weather sentences use only values refreshed in this run and go right after the
  greeting sentence; the PC opening is kept in `opening_base` so a second refresh does not stack them.
- Refresh runs only on the morning the issue is for (`for_date` == today); the app-open rule (refreshed_at older
  than 2 h, after 05:00) is applied on every `BriefRepo.refresh`. A drop with the same `issue`+`generated_at` as an
  already refreshed cache does not overwrite it. A source the PC listed in `hidden` is removed from it when the
  phone refreshes it. Garmin also updates `dial.sleep`.
- `today[]`: the merge removes exactly the entries with `source == "calendar"` and adds the phone's (also tagged
  `calendar`), then sorts by (start, title) and drops exact duplicates (first one wins).
- Garmin: DI access token only (`{"di_token", "exp"}`); the phone never refreshes it. `exp <= now` gives
  `token expired`, a 401/403 `token rejected`, an old garth payload `unsupported token format`. Requests use
  garminconnect 0.3.21's native headers with `Bearer <di_token>`: socialProfile (display name, cached), dailySleepData,
  bodyBattery/reports/daily (value at the first sample after sleep end, else the latest). Gmail: a small read-only
  IMAP client (EXAMINE + BODY.PEEK only) instead of Jakarta Mail.
