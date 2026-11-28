"""Bar-Ilan Inbar student portal connector (private).

!!! EVERYTHING in CONFIG below needs LIVE VERIFICATION against the real portal (URLs, form field
names, page paths, table header names). Inbar is a browser portal with no public API and possibly SSO / 2FA.
Path 1: httpx session + form login (fast, headless). Path 2: optional Playwright (lazy import) if path 1
cannot log in. Password is kept in keyring for re-login because the portal has no token mechanism.
"""
from __future__ import annotations

from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret, set_secret
from core.tools.registry import Tier, tool

CONFIG: dict[str, Any] = {
    "base": "https://inbar.biu.ac.il",                 # UNVERIFIED
    "login_path": "/",                                 # UNVERIFIED: page that contains the login form
    "user_field": None,                                # None = auto-detect first text/email/number input
    "pass_field": None,                                # None = auto-detect the password input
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
PROFILE_KEY, SESSION_KEY, PASS_KEY = "INBAR_PROFILE", "INBAR_SESSION", "INBAR_PASSWORD"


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
    secrets = [SecretSpec(name=PROFILE_KEY, label="Bar-Ilan Inbar username + password",
                          help_url=CONFIG["base"], kind="login")]

    # ---------- login ----------
    async def _login_httpx(self, user: str, pw: str) -> dict[str, str]:
        from bs4 import BeautifulSoup  # lazy
        async with U.client(base_url=CONFIG["base"]) as c:
            page = await c.get(CONFIG["login_path"])
            soup = BeautifulSoup(page.text, "html.parser")
            form = next((f for f in soup.find_all("form") if f.find("input", {"type": "password"})), None)
            if form is None:
                raise U.ConnectorError("Inbar login form not found (selectors need verification)")
            data = {i.get("name"): i.get("value", "") for i in form.find_all("input")
                    if i.get("name") and i.get("type") in ("hidden", None)}
            pwf = CONFIG["pass_field"] or form.find("input", {"type": "password"}).get("name")
            uf = CONFIG["user_field"] or next((i.get("name") for i in form.find_all("input")
                                               if i.get("type") in ("text", "email", "number", "tel") and i.get("name")), None)
            if not (pwf and uf):
                raise U.ConnectorError("Inbar login fields not detected (selectors need verification)")
            data[uf], data[pwf] = user, pw
            action = form.get("action") or CONFIG["login_path"]
            r = await c.post(action, data=data)
            low = r.text.lower()
            if r.status_code >= 400 or not any(m.lower() in low for m in CONFIG["success_markers"]):
                raise U.ConnectorError("Inbar login not confirmed (wrong password, 2FA/SSO, or markers need verification)")
            return {k: v for k, v in c.cookies.items()}

    async def _login_playwright(self, user: str, pw: str) -> dict[str, str]:
        try:
            from playwright.async_api import async_playwright  # lazy, optional
        except ImportError as e:
            raise U.ConnectorError("httpx login failed and Playwright is not installed") from e
        async with async_playwright() as p:
            b = await p.chromium.launch(headless=True)
            try:
                page = await b.new_page()
                await page.goto(CONFIG["base"] + CONFIG["login_path"])
                try:
                    await page.wait_for_selector("input[type=password]", timeout=10_000)
                except Exception as e:  # playwright TimeoutError: page has no login form
                    raise U.ConnectorError("Inbar login form not found (page layout needs verification)") from e
                await page.fill("input[type=password]", pw)
                await page.fill("input[type=text], input[type=email], input[type=number]", user)  # UNVERIFIED selector
                await page.keyboard.press("Enter")
                await page.wait_for_load_state("networkidle")
                body = (await page.content()).lower()
                if not any(m.lower() in body for m in CONFIG["success_markers"]):
                    raise U.ConnectorError("Inbar browser login not confirmed")
                return {c["name"]: c["value"] for c in await page.context.cookies()}
            except U.ConnectorError:
                raise
            except Exception as e:  # any other browser failure is a connector error, never a crash
                raise U.ConnectorError(f"Inbar browser login failed: {type(e).__name__}") from e
            finally:
                await b.close()

    async def _login_flow(self, user: str, pw: str) -> None:
        try:
            cookies = await self._login_httpx(user, pw)
        except U.ConnectorError as first:
            try:
                cookies = await self._login_playwright(user, pw)
            except U.ConnectorError:
                raise first
        set_secret(SESSION_KEY, U.jdump(cookies))

    async def login(self, **fields: Any) -> None:
        user, pw = fields.get("username"), fields.get("password")
        if not (user and pw):
            raise U.ConnectorError("username and password required")
        await self._login_flow(user, pw)
        set_secret(PROFILE_KEY, U.jdump({"username": user}))
        set_secret(PASS_KEY, pw)

    # ---------- data ----------
    async def _page(self, key: str) -> str:
        for attempt in (0, 1):
            cookies = U.jload(get_secret(SESSION_KEY))
            if not cookies or attempt:
                prof, pw = U.jload(get_secret(PROFILE_KEY)), get_secret(PASS_KEY)
                if not (prof and pw):
                    raise U.ConnectorError("Inbar not set up")
                await self._login_flow(prof["username"], pw)
                cookies = U.jload(get_secret(SESSION_KEY))
            async with U.client(base_url=CONFIG["base"], cookies=cookies) as c:
                r = await c.get(CONFIG["pages"][key])
            expired = r.status_code in (401, 403) or not any(m.lower() in r.text.lower() for m in CONFIG["success_markers"])
            if expired and attempt == 0:
                continue
            if r.status_code >= 400:
                raise U.ConnectorError(f"Inbar {key}: HTTP {r.status_code}")
            return r.text
        raise U.ConnectorError("Inbar session could not be refreshed")

    async def section(self, key: str) -> list[dict[str, Any]]:
        return parse_table(await self._page(key), CONFIG["columns"][key])[:40]

    async def health(self) -> tuple[bool, str | None]:
        try:
            if not get_secret(SESSION_KEY) and not get_secret(PASS_KEY):
                return False, "Inbar not set up"
            await self._page("grades")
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
