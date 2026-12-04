"""Lemida (Bar-Ilan Moodle) connector. Private.

Signin is Microsoft SSO, so the HUD opens an interactive window once and hands back only the
`MoodleSession*` cookie (POST /setup/login/lemida {"mode":"cookie"}). Data comes from Moodle's AJAX
service using that cookie; a pasted Security key (webservice token) remains as a fallback.
"""
from __future__ import annotations

import html as _html
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import delete_secret, get_secret, set_secret
from core.tools.registry import Tier, tool

log = logging.getLogger("jarvis.lemida")

BASE = "https://lemida.biu.ac.il"
HOST = "lemida.biu.ac.il"
LOGIN_URL = BASE + "/login/index.php"
TOKEN_KEY = "LEMIDA_TOKEN"          # legacy webservice token (kept readable for old installs)
PASTE_KEY = "LEMIDA_TOKEN_PASTE"    # fallback: Security key pasted by the user
SESSION_KEY = "LEMIDA_SESSION"      # "MoodleSession<suffix>=<value>" cookie from the SSO window
KEEPALIVE_MINUTES = 10
WINDOW_START_H, WINDOW_END_H = 7, 1   # keep-alive runs 07:00 -> 01:00 local

_COOKIE_RE = re.compile(r"^MoodleSession[A-Za-z0-9_]*=[^;\s,]{8,512}$")
_SESSKEY_RES = (re.compile(r'"sesskey"\s*:\s*"([A-Za-z0-9]{6,32})"'),
                re.compile(r'name="sesskey"\s+value="([A-Za-z0-9]{6,32})"'),
                re.compile(r'[?&]sesskey=([A-Za-z0-9]{6,32})'))
_USERID_RE = re.compile(r'"userId"\s*:\s*(\d+)')
_EXPIRED_CODES = {"servicerequireslogin", "requireloginerror", "invalidsesskey", "sessiontimedout", "notloggedin"}


class SessionExpired(U.ConnectorError):
    """The Lemida web session is gone (redirected to login / servicerequireslogin)."""


def in_keepalive_window(dt: datetime) -> bool:
    """True between 07:00 and 01:00 local time (the quiet 01:00-07:00 gap is skipped)."""
    return dt.hour >= WINDOW_START_H or dt.hour < WINDOW_END_H


def parse_sesskey(page: str) -> str | None:
    for rx in _SESSKEY_RES:
        m = rx.search(page or "")
        if m:
            return m.group(1)
    return None


def _strip(t: str) -> str:
    return U.clip(_html.unescape(re.sub(r"<[^>]+>", " ", t)), 120)


class LemidaConnector(Connector):
    id = "lemida"
    name = "Lemida (Bar-Ilan Moodle)"
    private = True
    refresh_minutes = 60
    secrets = [
        SecretSpec(name=SESSION_KEY, required=False, kind="sso",
                   label="Sign in with Bar-Ilan (Microsoft) once; only the Lemida session cookie is kept",
                   help_url=LOGIN_URL),
        SecretSpec(name=PASTE_KEY, required=False,
                   label="Optional fallback: Moodle -> Preferences -> Security keys -> "
                         "copy the 'Moodle mobile web service' key",
                   help_url=BASE + "/user/managetoken.php"),
    ]

    def __init__(self) -> None:
        self._userid: int | None = None
        self._sesskey: str | None = None
        self._expired = False
        self._notified = False

    # ---------------------------------------------------------------- login
    @staticmethod
    def token() -> str | None:
        return get_secret(PASTE_KEY) or get_secret(TOKEN_KEY)

    @staticmethod
    def session_cookie() -> str | None:
        return get_secret(SESSION_KEY)

    async def login(self, **fields: Any) -> dict[str, Any] | None:
        mode = fields.get("mode")
        if mode == "sso":
            return {"open_window": LOGIN_URL}
        if mode == "cookie":
            cookie = _clean_cookie(fields.get("cookie"))
            await self._verify_cookie(cookie)
            set_secret(SESSION_KEY, cookie)
            self._reset_state()
            return None
        raise U.ConnectorError('unknown login mode (expected "sso" or "cookie")')

    def _reset_state(self) -> None:
        self._userid = self._sesskey = None
        self._expired = self._notified = False

    async def _verify_cookie(self, cookie: str) -> None:
        try:
            async with U.client(headers={**U.BROWSER_HEADERS, "Cookie": cookie}) as c:
                await self._fetch_sesskey(c)
        except SessionExpired as e:
            raise U.ConnectorError("Lemida did not accept the session cookie; sign in again") from e
        except httpx.HTTPError as e:
            raise U.ConnectorError(f"Could not reach Lemida: {U.describe_http_error(e)}") from e

    # ------------------------------------------------------- session plumbing
    async def _fetch_sesskey(self, c: httpx.AsyncClient) -> str:
        r = await c.get(f"{BASE}/my/")
        r.raise_for_status()
        if "/login/" in r.url.path:
            raise SessionExpired("Lemida session expired")
        key = parse_sesskey(r.text)
        if not key:
            raise SessionExpired("Lemida page had no sesskey (not signed in?)")
        self._persist_rotation(c)
        mu = _USERID_RE.search(r.text)
        if mu:
            self._userid = int(mu.group(1))
        return key

    def _session_client(self) -> httpx.AsyncClient:
        cookie = self.session_cookie()
        if not cookie:
            raise SessionExpired("Lemida not linked") if self._expired else U.ConnectorError("Lemida not linked")
        return U.client(headers={**U.BROWSER_HEADERS, "Cookie": cookie})

    def _persist_rotation(self, c: httpx.AsyncClient) -> None:
        """If Moodle rotated the MoodleSession cookie, store the new value (never logged)."""
        old = self.session_cookie() or ""
        oldname = old.split("=", 1)[0]
        for ck in c.cookies.jar:
            if ck.name.startswith("MoodleSession") and ck.name == oldname and ck.value \
                    and f"{ck.name}={ck.value}" != old and _COOKIE_RE.match(f"{ck.name}={ck.value}"):
                set_secret(SESSION_KEY, f"{ck.name}={ck.value}")

    def _mark_expired(self) -> None:
        self._expired = True
        self._sesskey = None
        delete_secret(SESSION_KEY)

    async def _ajax(self, method: str, **args: Any) -> Any:
        """Call one Moodle AJAX service method with the session cookie (sesskey fetched from /my/)."""
        async with self._session_client() as c:
            for attempt in (0, 1):
                if not self._sesskey:
                    try:
                        self._sesskey = await self._fetch_sesskey(c)
                    except SessionExpired:
                        self._mark_expired()
                        raise
                r = await c.post(f"{BASE}/lib/ajax/service.php",
                                 params={"sesskey": self._sesskey, "info": method},
                                 json=[{"index": 0, "methodname": method, "args": args}])
                if "/login/" in r.url.path:
                    self._mark_expired()
                    raise SessionExpired("Lemida session expired")
                r.raise_for_status()
                try:
                    body = r.json()
                except ValueError as e:
                    raise U.ConnectorError("Lemida returned a non-JSON AJAX reply") from e
                item = body[0] if isinstance(body, list) and body else body
                if isinstance(item, dict) and item.get("error"):
                    exc = item.get("exception") or {}
                    code = str(exc.get("errorcode") or "")
                    if code == "invalidsesskey" and attempt == 0:
                        self._sesskey = None
                        continue
                    if code in _EXPIRED_CODES:
                        self._mark_expired()
                        raise SessionExpired("Lemida session expired")
                    raise U.ConnectorError(f"Lemida: {U.clip(exc.get('message') or code or 'AJAX error', 120)}")
                self._persist_rotation(c)
                return item.get("data") if isinstance(item, dict) else item
        raise U.ConnectorError("Lemida AJAX failed")

    async def _page(self, path: str) -> str:
        async with self._session_client() as c:
            r = await c.get(BASE + path)
            if "/login/" in r.url.path:
                self._mark_expired()
                raise SessionExpired("Lemida session expired")
            r.raise_for_status()
            return r.text

    # ------------------------------------------------------- webservice (token)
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

    def _use_session(self) -> bool:
        return not self.token() and bool(self.session_cookie())

    async def userid(self) -> int:
        if self._userid is None and self._use_session():
            async with self._session_client() as c:
                await self._fetch_sesskey(c)
        if self._userid is None:
            self._userid = int((await self._ws("core_webservice_get_site_info"))["userid"])
        return self._userid

    # ------------------------------------------------------------------ data
    async def courses(self) -> list[dict[str, Any]]:
        if not self._use_session():
            cs = await self._ws("core_enrol_get_users_courses", userid=await self.userid())
            return [{"id": c.get("id"), "name": U.clip(c.get("fullname"), 90), "short": c.get("shortname"),
                     "progress": c.get("progress")} for c in cs]
        try:
            data = await self._ajax("core_course_get_enrolled_courses_by_timeline_classification",
                                    offset=0, limit=0, classification="all", sort="fullname",
                                    customfieldname="", customfieldvalue="")
            return [{"id": c.get("id"), "name": U.clip(c.get("fullname"), 90), "short": c.get("shortname"),
                     "progress": c.get("progress")} for c in (data or {}).get("courses", [])]
        except SessionExpired:
            raise
        except Exception as e:  # noqa: BLE001
            log.info("lemida course AJAX failed (%s); parsing HTML", U.describe_http_error(e))
            return parse_courses_html(await self._page("/my/courses.php"))

    async def deadlines(self, days: int = 30) -> list[dict[str, Any]]:
        n = U.now()
        frm, to = int((n - timedelta(days=1)).timestamp()), int((n + timedelta(days=days)).timestamp())
        if self._use_session():
            res = await self._ajax("core_calendar_get_action_events_by_timesort", limitnum=50,
                                   timesortfrom=frm, timesortto=to, limittononsuspendedevents=True)
        else:
            res = await self._ws("core_calendar_get_action_events_by_timesort",
                                 timesortfrom=frm, timesortto=to, limitnum=50)
        out = []
        for e in (res or {}).get("events", []):
            ts = e.get("timesort") or e.get("timestart")
            due = datetime.fromtimestamp(ts, U.TZ) if ts else None
            act = e.get("action") or {}
            out.append({"id": e.get("id"), "name": U.clip(e.get("name"), 120),
                        "course": U.clip((e.get("course") or {}).get("fullname"), 80),
                        "course_id": (e.get("course") or {}).get("id"),
                        "due": due.isoformat(timespec="minutes") if due else None,
                        "due_iso": due.isoformat(timespec="seconds") if due else None,
                        "action": act.get("name"), "url": _abs(act.get("url") or e.get("url"))})
        out.sort(key=lambda x: x["due"] or "9999")
        return out

    async def replies(self, limit: int = 8) -> list[dict[str, Any]]:
        """Unread private messages and unread forum notifications addressed to the user."""
        uid = await self.userid()
        out: list[dict[str, Any]] = []
        errs = 0
        try:
            data = await self._call("core_message_get_conversations", userid=uid, limitfrom=0, limitnum=10,
                                    type=None, favourites=None, mergeself=True)
            for cv in (data or {}).get("conversations", []):
                if not (cv.get("unreadcount") or 0):
                    continue
                msgs = cv.get("messages") or []
                last = msgs[-1] if msgs else {}
                others = [m for m in cv.get("members", []) if m.get("id") != uid]
                who = (others[0].get("fullname") if others else None) or cv.get("name") or ""
                ts = last.get("timecreated")
                out.append({"id": f"lemida:msg:{cv.get('id')}", "kind": "message", "from": U.clip(who, 60),
                            "title": U.clip(cv.get("name") or who, 80), "summary": U.clip(_strip(last.get("text") or ""), 160),
                            "when_iso": datetime.fromtimestamp(ts, U.TZ).isoformat(timespec="minutes") if ts else None,
                            "url": f"{BASE}/message/index.php?id={others[0].get('id')}" if others and others[0].get("id")
                            else f"{BASE}/message/index.php"})
        except SessionExpired:
            raise
        except Exception as e:  # noqa: BLE001
            errs += 1
            log.info("lemida conversations failed: %s", U.describe_http_error(e))
        try:
            data = await self._call("message_popup_get_popup_notifications", useridto=uid, limit=20, offset=0)
            for nt in (data or {}).get("notifications", []):
                if nt.get("read") or "forum" not in str(nt.get("component") or nt.get("eventtype") or ""):
                    continue
                ts = nt.get("timecreated")
                out.append({"id": f"lemida:forum:{nt.get('id')}", "kind": "forum",
                            "from": U.clip(nt.get("userfromfullname"), 60),
                            "title": U.clip(nt.get("subject") or nt.get("shortenedsubject"), 100),
                            "summary": U.clip(_strip(nt.get("smallmessage") or ""), 160),
                            "when_iso": datetime.fromtimestamp(ts, U.TZ).isoformat(timespec="minutes") if ts else None,
                            "url": _abs(nt.get("contexturl"))})
        except SessionExpired:
            raise
        except Exception as e:  # noqa: BLE001
            errs += 1
            log.info("lemida notifications failed: %s", U.describe_http_error(e))
        if errs == 2:
            raise U.ConnectorError("Lemida messages unavailable")
        out.sort(key=lambda r: r["when_iso"] or "", reverse=True)
        return out[:limit]

    async def _call(self, fn: str, **args: Any) -> Any:
        """Same Moodle function through the session (AJAX) or the webservice token, whichever is linked."""
        if self._use_session():
            return await self._ajax(fn, **args)
        return await self._ws(fn, **{k: v for k, v in args.items() if v is not None})

    async def grades(self) -> list[dict[str, Any]]:
        if self._use_session():
            return parse_grades_html(await self._page("/grade/report/overview/index.php"))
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

    # ------------------------------------------------------------ keep-alive
    async def keepalive(self, now: datetime | None = None) -> dict[str, Any]:
        """Called every KEEPALIVE_MINUTES by the core scheduler. Never raises.

        Returns {"state": ..., "notify"?: toast-payload}; "notify" appears at most once per expiry.
        """
        now = now or U.now()
        if not in_keepalive_window(now):
            return {"state": "skipped"}
        if not self._expired:
            if not self.session_cookie() or self.token():
                return {"state": "nosession"}
            try:
                await self._touch()
                return {"state": "ok"}
            except SessionExpired:
                pass
            except Exception as e:  # noqa: BLE001  transient (network/5xx): not an expiry, no toast
                log.info("lemida keep-alive failed: %s", U.describe_http_error(e))
                return {"state": "error"}
        if self._notified:
            return {"state": "expired"}
        self._notified = True
        return {"state": "expired", "notify": {
            "level": "warn", "text": "Lemida session expired, sir \u2014 click to re-link",
            "action": {"type": "sso", "connector": self.id}}}

    async def _touch(self) -> None:
        try:
            await self._ajax("core_session_touch")
        except SessionExpired:
            raise
        except U.ConnectorError as e:
            if "nosuchfunction" in str(e).lower() or "unknown" in str(e).lower():
                await self._ajax("core_session_time_remaining")
            else:
                raise

    # ---------------------------------------------------------------- health
    async def health(self) -> tuple[bool, str | None]:
        try:
            if self.token():
                await self.userid()
                return True, None
            if not self.session_cookie():
                return False, "Lemida session expired - re-link" if self._expired else "Not linked yet"
            if not self._sesskey:
                async with self._session_client() as c:
                    self._sesskey = await self._fetch_sesskey(c)
            return True, None
        except SessionExpired:
            self._mark_expired()
            return False, "Lemida session expired - re-link"
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for key, fn in (("courses", self.courses), ("deadlines", self.deadlines), ("grades", self.grades),
                        ("replies", self.replies)):
            try:
                snap[key] = await fn()
            except Exception as e:  # noqa: BLE001
                snap[f"{key}_error"] = U.describe_http_error(e)
        prog = {c["id"]: c.get("progress") for c in snap.get("courses", []) if c.get("id") is not None}
        snap["deadlines"] = [{**d, "course_progress_pct": prog.get(d.get("course_id"))}
                             for d in snap.get("deadlines", [])[:15]]
        if "deadlines" in snap and not snap["deadlines"] and "deadlines_error" in snap:
            snap.pop("deadlines")
        return snap


def _abs(u: Any) -> str | None:
    u = str(u or "")
    if not u:
        return None
    return u if u.startswith("http") else BASE + (u if u.startswith("/") else "/" + u)


def _clean_cookie(raw: Any) -> str:
    """Accept 'MoodleSessionX=val' (optionally several joined by '; '); keep only MoodleSession* pairs."""
    pairs = [p.strip() for p in str(raw or "").split(";") if p.strip()]
    good = [p for p in pairs if _COOKIE_RE.match(p)]
    if not good:
        raise U.ConnectorError("no MoodleSession cookie supplied")
    return good[0]


def parse_courses_html(page: str) -> list[dict[str, Any]]:
    seen: dict[int, dict[str, Any]] = {}
    for m in re.finditer(r'<a[^>]+href="[^"]*/course/view\.php\?id=(\d+)[^"]*"[^>]*>(.*?)</a>', page or "", re.S):
        cid, name = int(m.group(1)), _strip(m.group(2))
        if name and cid not in seen:
            seen[cid] = {"id": cid, "name": name, "short": None, "progress": None}
    return list(seen.values())


def parse_grades_html(page: str) -> list[dict[str, Any]]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page or "", re.S):
        link = re.search(r'<a[^>]+href="[^"]*(?:/course/view|/grade/report/user/index)\.php\?id=(\d+)[^"]*"[^>]*>(.*?)</a>', row, re.S)
        cells = [_strip(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if not link or not cells:
            continue
        val = U.to_float(cells[-1].replace(",", "."))
        out.append({"course": _strip(link.group(2)), "grade": val, "display": cells[-1],
                    "scale": "0-100 (as reported by Lemida)"})
    return out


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


@tool(name="lemida_replies", tier=Tier.SAFE, private=True,
      description="Unread Lemida private messages and forum replies addressed to the user, with links.",
      schema={"type": "object", "properties": {}})
async def lemida_replies(**_: Any) -> dict[str, Any]:
    return await _wrap(lemida.replies, "replies")


@tool(name="lemida_courses", tier=Tier.SAFE, private=True,
      description="Courses the user is enrolled in on Lemida.", schema={"type": "object", "properties": {}})
async def lemida_courses(**_: Any) -> dict[str, Any]:
    return await _wrap(lemida.courses, "courses")


@tool(name="lemida_grades", tier=Tier.SAFE, private=True,
      description="Course grades from Lemida (0-100).", schema={"type": "object", "properties": {}})
async def lemida_grades(**_: Any) -> dict[str, Any]:
    return await _wrap(lemida.grades, "grades")
