# JARVIS-OS Connectors

Each connector lives in `core/connectors/<id>.py`, registers itself on import, and declares the secrets the setup wizard asks for. `private=True` data never leaves the local model. All text returned is fenced as untrusted by the core.

| Connector | Zohar provides | JARVIS learns | Tools |
|---|---|---|---|
| notion | Paste integration token (wizard opens notion.so/profile/integrations). Then share task/project pages with the integration (••• → Connections). | Today's + overdue tasks from every data source that has a date and a status or checkbox property, plus project hub pages. Hebrew preserved. | notion_search, notion_get_tasks (SAFE); notion_add_task, notion_update_task_status, notion_set_task_done (CONFIRM) |
| garmin (private) | Garmin email + password once (login form). Only tokens are stored, in the data dir; password is discarded. 429 → backoff then 15 min cooldown with a clear message. | Sleep score/hours, body battery, resting HR, stress, HRV status, training readiness, 7-day activities. | garmin_today, garmin_activities (SAFE, private) |
| calendar | Google Calendar → Settings → your calendar → "Secret address in iCal format"; paste. Several calendars: comma-separated. Read-only by design. | Next 7 days (recurring events expanded, Asia/Jerusalem), free slots, active focus/study blocks (titles containing focus, study, למידה, לימוד). | calendar_upcoming, calendar_free_slots, calendar_focus_blocks_now (SAFE) |
| lemida (private) | "Sign in with Microsoft" button once (a HUD window; only the `MoodleSession` cookie is kept, in the keyring). JARVIS pings the session every 10 min (07:00-01:00) and toasts once if it expires. Fallback: Preferences → Security keys → paste the "Moodle mobile web service" key. | Courses, upcoming deadlines, course grades. | lemida_deadlines, lemida_courses, lemida_grades, lemida_replies (SAFE, private) |
| mashov (private) | School code (semel), school year, username, password. Password kept in keyring (no token mechanism); session cookies cached. | Today's timetable, recent grades (0-100), homework, behaviour events. | mashov_today, mashov_grades (SAFE, private) |
| inbar (private) | Inbar username + password (kept in keyring for re-login; session cookies cached). | Grades, timetable, exam dates from portal tables. | inbar_overview (SAFE, private) |
| realit | Your class (e.g. יב-3). Optional: subjects you don't take (comma-separated words, e.g. מתמטיקה, משני, מוגבר) and subject:teacher pairs (e.g. פיזיקה:תבל רמי). | Upcoming exams, timetable changes and general messages from the school's public Shahaf timetable (realit.shahaf.site). | realit_announcements (SAFE) |
| weather | Nothing (Open-Meteo, Rishon LeZion). | Current conditions, 3-day forecast. | weather_now (SAFE) |
| gmail (private) | Gmail address + a Google App Password (myaccount.google.com → Security → App passwords; needs 2-step verification). Both kept only in the OS keyring. Read-only IMAP. | Unanswered mail from real people, for the morning brief's replies list. | gmail_needs_reply (SAFE, private) |

## Unverified (needs a live account to confirm)
- gmail: the "needs reply" filter (no reply from you in the thread, not a list or no-reply sender) is a heuristic.
- mashov: the events endpoints used by the brief are guesses.
- news feeds: checked live on 2026-12-04. Hack The Box address fixed; MIT News dropped (it refuses non-browser readers).
- realit: the school's own site (realit.org.il) is stale and now carries pages unrelated to the school, so it is no longer read. The Shahaf page layout (li.ChangesInfo rows) was checked live on 2026-12-04.
- mashov: unofficial API; all paths in `ENDPOINTS`, login body and response field names are from community knowledge.
- inbar: base URL, login form detection, page paths, table header keywords (`CONFIG`); Playwright fallback selectors.
- lemida: the AJAX service (`/lib/ajax/service.php`, sesskey from `M.cfg` on `/my/`), methods `core_session_touch`, `core_calendar_get_action_events_by_timesort`, `core_course_get_enrolled_courses_by_timeline_classification`, the HTML fallbacks for courses/grades, the Tauri landing-path detection (`/my/`, `/course/`), and whether sessions have an absolute lifetime are all unverified against the live site. The Chrome add-on in `extension/lemida-keepalive` shares these assumptions.
- garmin: library API drifts between versions; pinned `garminconnect>=0.2.30`; MFA accounts are not supported yet.
