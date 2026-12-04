"""Mashov (Israeli school system) connector - UNOFFICIAL API, endpoints UNVERIFIED against a live account.

Login shape follows the community clients (e.g. the `mashov-api` / Home Assistant integrations):
POST /api/login with JSON {semel, year, username, password, IsBiometric, appName, apiVersion, ...}.
Success sets cookies (MashovSessionID, uniquId, Csrf-Token) and returns JSON containing
accessToken.children[] (with childGuid) or userId. Subsequent calls need the cookies and header
X-Csrf-Token = value of the Csrf-Token cookie.
Mashov has no token mechanism we can keep, so the password is stored in keyring for re-login.

snapshot() keys (private=True):
  timetable_today [{"lesson","start","subject","teacher","room"}], grades [{"subject","grade","type","date","scale"}],
  homework [{"date","subject","text"}], behaviour [{"date","subject","event","justified"}]   (existing)
  events          [{"id": "mashov:<hash>", "kind": "test"|"change", "title": short Hebrew (<=70), "date_iso",
                    "subject", "source": "mashov"}] upcoming tests and schedule changes (room or time), soonest
                    first, max 12. Sources: ENDPOINTS["tests"] and ["changes"] (both UNVERIFIED guesses; a failing
                    endpoint only adds events_error) plus homework entries that mention a test (Hebrew keywords).
  *_error         per-section error text
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret, set_secret
from core.tools.registry import Tier, tool

BASE = "https://web.mashov.info"
# UNVERIFIED: all paths below. Single table so they are trivial to adjust.
ENDPOINTS = {
    "login": "/api/login",
    "timetable": "/api/students/{id}/timetable",
    "grades": "/api/students/{id}/grades",
    "behave": "/api/students/{id}/behave",
    "homework": "/api/students/{id}/homework",
    "tests": "/api/students/{id}/exams",              # UNVERIFIED guess
    "changes": "/api/students/{id}/timetable/changes",  # UNVERIFIED guess
}
LOGIN_EXTRA = {"IsBiometric": False, "appName": "info.mashov.students", "apiVersion": "3.20210425",
               "appVersion": "3.20210425", "appBuild": "3.20210425", "deviceUuid": "chrome",
               "devicePlatform": "chrome", "deviceManufacturer": "windows", "deviceModel": "desktop",
               "deviceVersion": "120.0.0.0"}
PROFILE_KEY, SESSION_KEY, PASS_KEY = "MASHOV_PROFILE", "MASHOV_SESSION", "MASHOV_PASSWORD"


# Default Israeli school bell schedule (lesson 1..10); adjust if the school differs.
BELL_STARTS = ["08:00", "08:45", "09:45", "10:30", "11:30", "12:15", "13:15", "14:00", "14:45", "15:30"]


class MashovConnector(Connector):
    id = "mashov"
    name = "Mashov (school)"
    private = True
    refresh_minutes = 60
    secrets = [SecretSpec(
        name=PROFILE_KEY,
        label="Mashov: school code (semel), school year (e.g. 2027), student username and password",
        help_url="https://web.mashov.info/students/login", kind="login")]
    login_fields = [{"name": "semel", "label": "School code (semel)"},
                    {"name": "year", "label": "School year (e.g. 2027)"},
                    {"name": "username", "label": "Username"},
                    {"name": "password", "label": "Password", "secret": True}]

    def __init__(self) -> None:
        self._http = None

    async def _do_login(self, semel: str, year: int, user: str, pw: str) -> dict[str, Any]:
        body = {"semel": str(semel), "year": int(year), "username": user, "password": pw, **LOGIN_EXTRA}
        async with U.client(base_url=BASE) as c:
            r = await c.post(ENDPOINTS["login"], json=body)
            if r.status_code in (401, 403):
                raise U.ConnectorError("Mashov rejected the credentials")
            if r.status_code >= 400:
                raise U.ConnectorError(f"Mashov login failed (HTTP {r.status_code}); the unofficial API may have changed")
            data = r.json()
            cookies = {k: v for k, v in c.cookies.items()}
        tok = data.get("accessToken") or {}
        kids = tok.get("children") or []
        student = (kids[0].get("childGuid") if kids else None) or tok.get("userId") or data.get("userId")
        if not student:
            raise U.ConnectorError("Mashov login succeeded but no student id found in response (unverified shape)")
        csrf = cookies.get("Csrf-Token") or cookies.get("csrf-token")
        set_secret(SESSION_KEY, U.jdump({"cookies": cookies, "csrf": csrf, "student": student}))
        return {"student": student, "cookies": cookies, "csrf": csrf}

    async def login(self, **fields: Any) -> None:
        semel = fields.get("semel") or fields.get("school")
        year = fields.get("year")
        user, pw = fields.get("username"), fields.get("password")
        if not (semel and year and user and pw):
            raise U.ConnectorError("semel, year, username and password are required")
        await self._do_login(str(semel), int(year), user, pw)
        set_secret(PROFILE_KEY, U.jdump({"semel": str(semel), "year": int(year), "username": user}))
        set_secret(PASS_KEY, pw)

    async def _session(self, fresh: bool = False) -> dict[str, Any]:
        sess = U.jload(get_secret(SESSION_KEY))
        if sess and not fresh:
            return sess
        prof, pw = U.jload(get_secret(PROFILE_KEY)), get_secret(PASS_KEY)
        if not (prof and pw):
            raise U.ConnectorError("Mashov not set up")
        return await self._do_login(prof["semel"], prof["year"], prof["username"], pw)

    async def _get(self, key: str) -> Any:
        for attempt in (0, 1):
            sess = await self._session(fresh=bool(attempt))
            headers = {"X-Csrf-Token": sess.get("csrf") or ""}
            async with U.client(base_url=BASE, cookies=sess.get("cookies") or {}, headers=headers) as c:
                r = await c.get(ENDPOINTS[key].format(id=sess["student"]))
            if r.status_code in (401, 403) and attempt == 0:
                continue  # session expired -> relogin once
            if r.status_code >= 400:
                raise U.ConnectorError(f"Mashov {key}: HTTP {r.status_code}")
            return r.json()

    # ---- parsing (field names UNVERIFIED; adaptive with fallbacks) ----
    @staticmethod
    def _g(d: dict, *keys: str) -> Any:
        for k in keys:
            if d.get(k) not in (None, ""):
                return d[k]
        return None

    @staticmethod
    def _lesson_start(lesson: Any) -> str | None:
        """ISO start (Asia/Jerusalem) of today's lesson number. Mashov's timetable has no clock times,
        so a default bell schedule is used; the phone link needs it to compute wake-up times."""
        try:
            n = int(lesson)
        except (TypeError, ValueError):
            return None
        if not 1 <= n <= len(BELL_STARTS):
            return None
        hh, mm = BELL_STARTS[n - 1].split(":")
        return U.now().replace(hour=int(hh), minute=int(mm), second=0, microsecond=0).isoformat(timespec="minutes")

    async def timetable_today(self) -> list[dict[str, Any]]:
        data = await self._get("timetable")
        wd = (U.now().weekday() + 1) % 7 + 1  # Mashov: Sunday = 1
        out = []
        for row in data if isinstance(data, list) else []:
            tt = row.get("timeTable") or row
            if int(self._g(tt, "day") or 0) != wd:
                continue
            gd = row.get("groupDetails") or {}
            teachers = ", ".join(t.get("teacherName", "") for t in gd.get("groupTeachers", []) if isinstance(t, dict))
            lesson = self._g(tt, "lesson")
            out.append({"lesson": lesson, "start": self._lesson_start(lesson),
                        "subject": self._g(gd, "subjectName", "groupName"),
                        "teacher": teachers or None, "room": self._g(tt, "roomNum")})
        out.sort(key=lambda x: x["lesson"] or 0)
        return out

    async def grades(self, limit: int = 15) -> list[dict[str, Any]]:
        data = await self._get("grades")
        rows = sorted((r for r in data if isinstance(r, dict)) if isinstance(data, list) else [],
                      key=lambda r: str(self._g(r, "eventDate", "timestamp") or ""), reverse=True)
        return [{"subject": self._g(r, "subjectName", "groupName"), "grade": U.to_float(r.get("grade")),
                 "type": self._g(r, "gradeType", "gradingEvent"), "date": str(self._g(r, "eventDate", "timestamp") or "")[:10],
                 "scale": "0-100"} for r in rows[:limit]]

    async def homework(self, days: int = 7) -> list[dict[str, Any]]:
        data = await self._get("homework")
        cutoff = (U.now() - timedelta(days=days)).date().isoformat()
        out = []
        for r in data if isinstance(data, list) else []:
            d = str(self._g(r, "lessonDate", "date") or "")[:10]
            if d and d < cutoff:
                continue
            out.append({"date": d, "subject": self._g(r, "subjectName", "subject"),
                        "text": U.clip(self._g(r, "homework", "remark", "text"), 200)})
        return out[:20]

    async def behaviour(self, limit: int = 10) -> list[dict[str, Any]]:
        data = await self._get("behave")
        out = []
        for r in (data if isinstance(data, list) else [])[:limit]:
            out.append({"date": str(self._g(r, "lessonDate", "date") or "")[:10],
                        "subject": self._g(r, "subject", "subjectName"),
                        "event": self._g(r, "achvaName", "achva", "eventName"),
                        "justified": self._g(r, "justification", "justificationId")})
        return out

    async def events(self, days: int = 21) -> list[dict[str, Any]]:
        """Upcoming tests and schedule changes, normalised to {id, kind, title, date_iso, subject, source}."""
        today = U.now().date().isoformat()
        horizon = (U.now() + timedelta(days=days)).date().isoformat()
        out: list[dict[str, Any]] = []
        errs = 0

        def add(kind: str, subject: Any, date: Any, title: str) -> None:
            d = str(date or "")[:10] or None
            if d and not (today <= d <= horizon):
                return
            out.append({"id": U.stable_id("mashov", kind, subject, d, title), "kind": kind,
                        "title": U.clip(title, 70), "date_iso": d, "subject": subject, "source": "mashov"})

        try:
            for r in (await self._get("tests")) or []:
                if isinstance(r, dict):
                    subj = self._g(r, "subjectName", "subject", "groupName")
                    add("test", subj, self._g(r, "examDate", "date", "eventDate", "lessonDate"),
                        f"מבחן ב{subj}" if subj else "מבחן")
        except Exception:  # noqa: BLE001
            errs += 1
        try:
            for r in (await self._get("changes")) or []:
                if not isinstance(r, dict):
                    continue
                subj = self._g(r, "subjectName", "subject", "groupName")
                room, old = self._g(r, "roomNum", "newRoom", "room"), self._g(r, "oldRoomNum", "oldRoom")
                lesson = self._g(r, "lesson", "lessonNum")
                what = self._g(r, "changeType", "remark", "text", "description")
                title = " ".join(str(x) for x in (
                    "שינוי" + (f" ב{subj}" if subj else ""),
                    f"שיעור {lesson}" if lesson else None,
                    f"חדר {old} ל{room}" if room and old else (f"חדר {room}" if room else None),
                    f"({what})" if what and not room else None) if x)
                add("change", subj, self._g(r, "lessonDate", "date", "eventDate"), title)
        except Exception:  # noqa: BLE001
            errs += 1
        try:
            for r in await self.homework(days=14):
                if U.classify_school_text(r.get("text")) == "test":
                    add("test", r.get("subject"), U.extract_date(r.get("text")) or r.get("date"),
                        f"מבחן ב{r.get('subject')}" if r.get("subject") else "מבחן")
        except Exception:  # noqa: BLE001
            errs += 1
        if errs == 3:
            raise U.ConnectorError("Mashov events unavailable")
        seen, uniq = set(), []
        for e in sorted(out, key=lambda x: x["date_iso"] or "9999"):
            if e["id"] not in seen:
                seen.add(e["id"])
                uniq.append(e)
        return uniq[:12]

    async def health(self) -> tuple[bool, str | None]:
        try:
            await self._session()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for key, fn in (("timetable_today", self.timetable_today), ("grades", self.grades),
                        ("homework", self.homework), ("behaviour", self.behaviour), ("events", self.events)):
            try:
                snap[key] = await fn()
            except Exception as e:  # noqa: BLE001
                snap[f"{key}_error"] = U.describe_http_error(e)
        return snap


mashov = register(MashovConnector())


@tool(name="mashov_today", tier=Tier.SAFE, private=True,
      description="Today's school timetable and homework from Mashov.",
      schema={"type": "object", "properties": {}})
async def mashov_today(**_: Any) -> dict[str, Any]:
    try:
        return {"ok": True, "timetable": await mashov.timetable_today(), "homework": await mashov.homework()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="mashov_grades", tier=Tier.SAFE, private=True,
      description="Recent school grades (0-100) and behaviour events from Mashov.",
      schema={"type": "object", "properties": {}})
async def mashov_grades(**_: Any) -> dict[str, Any]:
    try:
        return {"ok": True, "grades": await mashov.grades(), "behaviour": await mashov.behaviour()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}
