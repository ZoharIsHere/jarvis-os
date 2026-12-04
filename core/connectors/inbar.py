"""Bar-Ilan Inbar student portal connector (private).

Inbar signs in with ID number + SMS code (or Microsoft SSO), so JARVIS never handles credentials: the HUD
opens the real login page in its own window, the user signs in there, and the HUD hands core only the
session cookies of inbar.biu.ac.il. A keep-alive ping stops the session from expiring.
Login/landing paths were verified live (Nov 2026); data page paths and table headers still need verification.

snapshot() keys (private=True):
  grades          [{"course","grade" (raw text),"semester"}]  (existing, unchanged)
  timetable       [{"course","day","time","room"}]            (existing)
  exams           [{"course","date","time","room"}]           (existing, raw text)
  grades_new      [{"course","grade": float 0-100,"first_seen": ISO}] grades first seen in the last 3 days.
                  The first ever read only records a baseline (nothing is reported as new). State is kept in
                  <data dir>/inbar/grades_seen.json (course names and grades only).
  exams_upcoming  [{"course","date_iso","time","room"}] exams dated today or later, soonest first (max 10)
  *_error         per-section error text
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import logging

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret, set_secret
from core.tools.registry import Tier, tool

CONFIG: dict[str, Any] = {
    "base": "https://inbar.biu.ac.il",
    "login_path": "/Live/Login.aspx?ReturnUrl=/Live/main.aspx",   # verified: ID number + SMS code form
    "home_path": "/Live/main.aspx",                               # verified: landing page after sign-in
    "success_markers": ["logout", "התנתק", "יציאה"],   # UNVERIFIED: text present only when logged in
    "pages": {                                         # UNVERIFIED paths
        "grades": "/Student/Grades",
        "timetable": "/Student/Schedule",
        "exams": "/Student/Exams",
    },
    # UNVERIFIED header keywords used to pick columns out of <table>s
    "columns": {
        "grades": {"course": ["קורס", "course"], "grade": ["ציון", "grade"], "semester": ["סמסטר", "semester"]},
        "timetable": {"course": ["קורס", "course"], "day": ["יום", "day"], "time": ["שעה", "time"], "room": ["חדר", "room"]},
        "exams": {"course": ["קורס", "course"], "date": ["תאריך", "date"], "time": ["שעה", "time"], "room": ["חדר", "room"]},
    },
}
log = logging.getLogger("jarvis.inbar")
SESSION_KEY = "INBAR_SESSION"
LOGIN_URL = CONFIG["base"] + CONFIG["login_path"]


def parse_cookie_header(raw: Any) -> dict[str, str]:
    """'a=1; b=2' -> {'a': '1', 'b': '2'} (values never logged)."""
    out: dict[str, str] = {}
    for part in str(raw or "").split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k and v and len(k) < 128 and "\n" not in v:
            out[k] = v
    return out


def is_login_page(r: Any) -> bool:
    return "login.aspx" in str(getattr(r, "url", "")).lower() or r.status_code in (401, 403)


def parse_table(html: str, cols: dict[str, list[str]]) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup  # lazy
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        heads = [h.get_text(" ", strip=True).lower() for h in table.find_all("th")]
        if not heads:
            first = table.find("tr")
            heads = [c.get_text(" ", strip=True).lower() for c in first.find_all(["td"])] if first else []
        idx = {k: next((i for i, h in enumerate(heads) if any(w in h for w in ws)), None) for k, ws in cols.items()}
        if sum(v is not None for v in idx.values()) < 2:
            continue
        rows = []
        for tr in table.find_all("tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(tds) < len(heads) or not tds:
                continue
            rows.append({k: (tds[i] if i is not None and i < len(tds) else None) for k, i in idx.items()})
        return rows
    return []


class InbarConnector(Connector):
    id = "inbar"
    name = "Inbar (Bar-Ilan portal)"
    private = True
    refresh_minutes = 120
    secrets = [SecretSpec(name=SESSION_KEY, label="Bar-Ilan Inbar: sign in with your ID number + SMS code",
                          help_url=LOGIN_URL, kind="sso")]

    # ---------- login (user signs in themselves in the HUD's window) ----------
    async def login(self, **fields: Any) -> dict[str, Any] | None:
        mode = fields.get("mode")
        if mode == "sso":
            return {"open_window": LOGIN_URL}
        if mode == "cookie":
            cookies = parse_cookie_header(fields.get("cookie"))
            if not cookies:
                raise U.ConnectorError("no Inbar session cookies received")
            async with U.client(base_url=CONFIG["base"], cookies=cookies, headers=U.BROWSER_HEADERS) as c:
                r = await c.get(CONFIG["home_path"])
            if is_login_page(r):
                # names only, never values: tells us which cookie the portal expected
                log.warning("inbar session rejected: final=%s status=%s cookies=%s",
                            r.url.path, r.status_code, sorted(cookies))
                raise U.ConnectorError(
                    f"Inbar sent JARVIS back to its login page (HTTP {r.status_code}) with cookies "
                    f"{', '.join(sorted(cookies))}; sign in again")
            set_secret(SESSION_KEY, U.jdump(cookies))
            return None
        raise U.ConnectorError('unknown login mode (expected "sso" or "cookie")')

    # ---------- data ----------
    async def _page(self, key_or_path: str) -> str:
        cookies = U.jload(get_secret(SESSION_KEY))
        if not cookies:
            raise U.ConnectorError("Inbar not linked: sign in from JARVIS setup")
        path = CONFIG["pages"].get(key_or_path, key_or_path)
        async with U.client(base_url=CONFIG["base"], cookies=cookies, headers=U.BROWSER_HEADERS) as c:
            r = await c.get(path)
        if is_login_page(r):
            raise U.ConnectorError("Inbar session expired: sign in again from JARVIS setup")
        if r.status_code >= 400:
            raise U.ConnectorError(f"Inbar {key_or_path}: HTTP {r.status_code}")
        return r.text

    async def keepalive(self, now: datetime | None = None) -> dict[str, Any]:
        """Touch the portal every 10 min (07:00-01:00) so the ASP.NET session never times out."""
        now = now or datetime.now()
        if not (now.hour >= 7 or now.hour < 1) or not get_secret(SESSION_KEY):
            return {"skipped": True}
        try:
            await self._page(CONFIG["home_path"])
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": U.describe_http_error(e)}

    @staticmethod
    def _seen_path():
        return U.data_dir("inbar") / "grades_seen.json"

    def new_grades(self, rows: list[dict[str, Any]], days: int = 3) -> list[dict[str, Any]]:
        """Compare against remembered grades; remember first-seen time. Idempotent across repeated reads."""
        seen = U.jload(self._seen_path().read_text("utf-8") if self._seen_path().exists() else None, None)
        baseline = seen is None
        seen = seen or {}
        n = U.now()
        for r in rows:
            g = U.to_float(r.get("grade"))
            if g is None or not 0 <= g <= 100 or not r.get("course"):
                continue
            key = f"{r['course']}|{r.get('semester') or ''}"
            if key not in seen or seen[key]["grade"] != g:
                seen[key] = {"grade": g, "course": r["course"], "first_seen": None if baseline else n.isoformat(timespec="seconds")}
        try:
            self._seen_path().write_text(U.jdump(seen), "utf-8")
        except OSError:
            pass
        cutoff = (n - timedelta(days=days)).isoformat()
        return sorted(({"course": v["course"], "grade": v["grade"], "first_seen": v["first_seen"]}
                       for v in seen.values() if v.get("first_seen") and v["first_seen"] >= cutoff),
                      key=lambda x: x["first_seen"], reverse=True)

    @staticmethod
    def upcoming_exams(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        today = U.now().date().isoformat()
        out = []
        for r in rows:
            d = U.extract_date(r.get("date"))
            if d and d >= today:
                out.append({"course": r.get("course"), "date_iso": d, "time": r.get("time"), "room": r.get("room")})
        return sorted(out, key=lambda x: x["date_iso"])[:10]

    async def section(self, key: str) -> list[dict[str, Any]]:
        return parse_table(await self._page(key), CONFIG["columns"][key])[:40]

    async def health(self) -> tuple[bool, str | None]:
        try:
            if not get_secret(SESSION_KEY):
                return False, "Inbar not linked"
            await self._page(CONFIG["home_path"])
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {}
        for key in ("grades", "timetable", "exams"):
            try:
                snap[key] = await self.section(key)
            except Exception as e:  # noqa: BLE001
                snap[f"{key}_error"] = U.describe_http_error(e)
        if "grades" in snap:
            snap["grades_new"] = self.new_grades(snap["grades"])
        if "exams" in snap:
            snap["exams_upcoming"] = self.upcoming_exams(snap["exams"])
        return snap


inbar = register(InbarConnector())


@tool(name="inbar_overview", tier=Tier.SAFE, private=True,
      description="Bar-Ilan Inbar portal: grades, timetable and exam dates. section: grades|timetable|exams|all.",
      schema={"type": "object", "properties": {"section": {"type": "string", "enum": ["grades", "timetable", "exams", "all"]}}})
async def inbar_overview(section: str = "all", **_: Any) -> dict[str, Any]:
    if section == "all":
        s = await inbar.snapshot()
        return {"ok": not all(k.endswith("_error") for k in s), **s}
    if section not in CONFIG["pages"]:
        return {"ok": False, "error": "unknown section"}
    try:
        return {"ok": True, section: await inbar.section(section)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}
