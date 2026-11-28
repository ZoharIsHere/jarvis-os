# JARVIS-OS Connectors

Each connector lives in `core/connectors/<id>.py`, registers itself on import, and declares the secrets the setup wizard asks for. `private=True` data never leaves the local model. All text returned is fenced as untrusted by the core.

| Connector | Zohar provides | JARVIS learns | Tools |
|---|---|---|---|
| notion | Paste integration token (wizard opens notion.so/profile/integrations). Then share task/project pages with the integration (••• → Connections). | Today's + overdue tasks from every data source that has a date and a status or checkbox property, plus project hub pages. Hebrew preserved. | notion_search, notion_get_tasks (SAFE); notion_add_task, notion_update_task_status (CONFIRM) |
| garmin (private) | Garmin email + password once (login form). Only tokens are stored, in the data dir; password is discarded. 429 → backoff then 15 min cooldown with a clear message. | Sleep score/hours, body battery, resting HR, stress, HRV status, training readiness, 7-day activities. | garmin_today, garmin_activities (SAFE, private) |
| calendar | Google Calendar → Settings → your calendar → "Secret address in iCal format"; paste. Several calendars: comma-separated. Read-only by design. | Next 7 days (recurring events expanded, Asia/Jerusalem), free slots, active focus/study blocks (titles containing focus, study, למידה, לימוד). | calendar_upcoming, calendar_free_slots, calendar_focus_blocks_now (SAFE) |
| lemida (private) | Lemida username + password (only a Moodle token is stored). If SSO blocks it: Preferences → Security keys → copy "Moodle mobile web service" key and paste into the fallback field. | Courses, upcoming deadlines, course grades. | lemida_deadlines, lemida_courses, lemida_grades (SAFE, private) |
| mashov (private) | School code (semel), school year, username, password. Password kept in keyring (no token mechanism); session cookies cached. | Today's timetable, recent grades (0-100), homework, behaviour events. | mashov_today, mashov_grades (SAFE, private) |
| inbar (private) | Inbar username + password (kept in keyring for re-login; session cookies cached). | Grades, timetable, exam dates from portal tables. | inbar_overview (SAFE, private) |
| realit | Nothing. | Latest announcements from the public school site. | realit_announcements (SAFE) |
| weather | Nothing (Open-Meteo, Rishon LeZion). | Current conditions, 3-day forecast. | weather_now (SAFE) |

## Unverified (needs a live account to confirm)
- mashov: unofficial API; all paths in `ENDPOINTS`, login body and response field names are from community knowledge.
- inbar: base URL, login form detection, page paths, table header keywords (`CONFIG`); Playwright fallback selectors.
- realit: base URL/paths/CSS selectors (`CONFIG`).
- lemida: token endpoint may be disabled by SSO; fallback is the pasted Security key.
- garmin: library API drifts between versions; pinned `garminconnect>=0.2.30`; MFA accounts are not supported yet.
