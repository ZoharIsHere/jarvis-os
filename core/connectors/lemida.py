"""Lemida (Bar-Ilan Moodle) connector via the Moodle mobile web-service API. Private."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import delete_secret, get_secret, set_secret
from core.tools.registry import Tier, tool

BASE = "https://lemida.biu.ac.il"
TOKEN_KEY = "LEMIDA_TOKEN"
PASTE_KEY = "LEMIDA_TOKEN_PASTE"


class LemidaConnector(Connector):
    id = "lemida"
    name = "Lemida (Bar-Ilan Moodle)"
    private = True
    refresh_minutes = 60
    secrets = [
        SecretSpec(name=TOKEN_KEY, label="Lemida username + password (only a Moodle token is stored)",
                   help_url=BASE + "/login/index.php", kind="login"),
        SecretSpec(name=PASTE_KEY, required=False,
                   label="Only if login above fails (SSO): Moodle → Preferences → Security keys → "
                         "copy the 'Moodle mobile web service' key",
                   help_url=BASE + "/user/managetoken.php"),
    ]

    def __init__(self) -> None:
        self._userid: int | None = None

    @staticmethod
    def token() -> str | None:
        return get_secret(TOKEN_KEY) or get_secret(PASTE_KEY)

    async def login(self, **fields: Any) -> None:
        user, pw = fields.get("username"), fields.get("password")
        if not user or not pw:
            raise U.ConnectorError("username and password required")
        try:
            async with U.client() as c:
                r = await c.post(f"{BASE}/login/token.php",
                                 data={"username": user, "password": pw, "service": "moodle_mobile_app"})
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise U.ConnectorError(f"Could not reach Lemida: {U.describe_http_error(e)}") from e
        if data.get("token"):
            set_secret(TOKEN_KEY, data["token"])
            self._userid = None
            return
        code = data.get("errorcode", "")
        if code == "invalidlogin":
            raise U.ConnectorError("Lemida rejected the username/password")
        raise U.ConnectorError(
            "Lemida does not allow password token login (SSO or web service disabled: "
            f"{U.clip(data.get('error') or code, 100)}). Open Lemida → Preferences → Security keys "
            "and paste the 'Moodle mobile web service' key into the LEMIDA_TOKEN_PASTE field.")

    async def _ws(self, fn: str, **params: Any) -> Any:
        tok = self.token()
        if not tok:
            raise U.ConnectorError("Lemida not set up")
        async with U.client() as c:
            r = await c.post(f"{BASE}/webservice/rest/server.php",
                             data={"wstoken": tok, "wsfunction": fn, "moodlewsrestformat": "json", **params})
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict) and data.get("exception"):
            if data.get("errorcode") == "invalidtoken":
                delete_secret(TOKEN_KEY)
                raise U.ConnectorError("Lemida token expired - log in again")
            raise U.ConnectorError(f"Lemida: {U.clip(data.get('message') or data.get('errorcode'), 120)}")
        return data

    async def userid(self) -> int:
        if self._userid is None:
            self._userid = int((await self._ws("core_webservice_get_site_info"))["userid"])
        return self._userid

    async def courses(self) -> list[dict[str, Any]]:
        cs = await self._ws("core_enrol_get_users_courses", userid=await self.userid())
        return [{"id": c.get("id"), "name": U.clip(c.get("fullname"), 90), "short": c.get("shortname"),
                 "progress": c.get("progress")} for c in cs]

    async def deadlines(self, days: int = 30) -> list[dict[str, Any]]:
        n = U.now()
        res = await self._ws("core_calendar_get_action_events_by_timesort",
                             timesortfrom=int((n - timedelta(days=1)).timestamp()),
                             timesortto=int((n + timedelta(days=days)).timestamp()), limitnum=50)
        out = []
        for e in res.get("events", []):
            ts = e.get("timesort") or e.get("timestart")
            due = datetime.fromtimestamp(ts, U.TZ) if ts else None
            out.append({"name": U.clip(e.get("name"), 120), "course": U.clip((e.get("course") or {}).get("fullname"), 80),
                        "due": due.isoformat(timespec="minutes") if due else None,
                        "action": (e.get("action") or {}).get("name"), "url": e.get("url")})
        out.sort(key=lambda x: x["due"] or "9999")
        return out

    async def grades(self) -> list[dict[str, Any]]:
        res = await self._ws("gradereport_overview_get_course_grades", userid=await self.userid())
        names = {c["id"]: c["name"] for c in await self.courses()}
        out = []
        for g in res.get("grades", []):
            raw = U.to_float(g.get("rawgrade"))
            if raw is None:
                raw = U.to_float(g.get("grade"))
            out.append({"course": names.get(g.get("courseid"), str(g.get("courseid"))),
                        "grade": raw, "display": g.get("grade"), "scale": "0-100 (as reported by Lemida)"})
        return out

    async def health(self) -> tuple[bool, str | None]:
        try:
            await self.userid()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for key, fn in (("courses", self.courses), ("deadlines", self.deadlines), ("grades", self.grades)):
            try:
                snap[key] = await fn()
            except Exception as e:  # noqa: BLE001
                snap[f"{key}_error"] = U.describe_http_error(e)
        return snap


lemida = register(LemidaConnector())


async def _wrap(fn, key: str, **kw: Any) -> dict[str, Any]:
    try:
        return {"ok": True, key: await fn(**kw)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="lemida_deadlines", tier=Tier.SAFE, private=True,
      description="Upcoming Lemida (Moodle) assignment/quiz deadlines, next N days (default 30).",
      schema={"type": "object", "properties": {"days": {"type": "integer"}}})
async def lemida_deadlines(days: int = 30, **_: Any) -> dict[str, Any]:
    return await _wrap(lemida.deadlines, "deadlines", days=int(days))


@tool(name="lemida_courses", tier=Tier.SAFE, private=True,
      description="Courses the user is enrolled in on Lemida.", schema={"type": "object", "properties": {}})
async def lemida_courses(**_: Any) -> dict[str, Any]:
    return await _wrap(lemida.courses, "courses")


@tool(name="lemida_grades", tier=Tier.SAFE, private=True,
      description="Course grades from Lemida (0-100).", schema={"type": "object", "properties": {}})
async def lemida_grades(**_: Any) -> dict[str, Any]:
    return await _wrap(lemida.grades, "grades")
