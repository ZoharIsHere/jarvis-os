"""Shared helpers for connectors. Import-safe: no heavy libs at module level."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

TZ = ZoneInfo("Asia/Jerusalem")
USER_AGENT = "JARVIS-OS/1.0 (+personal assistant)"
# Must equal SSO_USER_AGENT in desktop/src-tauri/src/lib.rs: portals behind session firewalls (Inbar's F5)
# reject a session presented by a different client than the browser window that created it.
BROWSER_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0")
BROWSER_HEADERS = {"User-Agent": BROWSER_USER_AGENT,
                   "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                   "Accept-Language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7"}
DEFAULT_TIMEOUT = 20.0


class ConnectorError(Exception):
    """Human-readable error. Message is safe to show in the setup wizard (never contains secrets)."""


def now() -> datetime:
    return datetime.now(TZ)


def data_dir(*parts: str) -> Path:
    """Per-user data dir (%APPDATA%/jarvis-os on Windows). Override with JARVIS_DATA_DIR."""
    base = os.environ.get("JARVIS_DATA_DIR")
    if base:
        root = Path(base)
    elif os.environ.get("APPDATA"):
        root = Path(os.environ["APPDATA"]) / "jarvis-os"
    else:
        root = Path.home() / ".jarvis-os"
    p = root.joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def client(**kw: Any) -> httpx.AsyncClient:
    """Async client with sane defaults. Tests mock it with respx."""
    kw.setdefault("timeout", DEFAULT_TIMEOUT)
    kw.setdefault("follow_redirects", True)
    headers = {"User-Agent": USER_AGENT, **(kw.pop("headers", None) or {})}
    return httpx.AsyncClient(headers=headers, **kw)


def clip(text: Any, n: int = 200) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def describe_http_error(e: Exception) -> str:
    """Short error text without URLs carrying secrets."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    if isinstance(e, httpx.TimeoutException):
        return "timed out"
    if isinstance(e, httpx.TransportError):
        return "network error"
    if isinstance(e, ConnectorError):
        return str(e)
    return f"{type(e).__name__}: {clip(e, 120)}"


def jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def jload(s: str | None, default: Any = None) -> Any:
    try:
        return json.loads(s) if s else default
    except Exception:
        return default


def to_float(v: Any) -> float | None:
    try:
        return float(str(v).replace("%", "").strip())
    except Exception:
        return None


# ---------------------------------------------------------------- brief helpers
_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?!\d)")


def hhmm(dt: datetime | None) -> str | None:
    """'HH:MM' in Israel time, or None."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ).strftime("%H:%M")


def extract_date(text: Any, today: datetime | None = None) -> str | None:
    """First dd/mm[/yy[yy]] or dd.mm[.yy] found in free text -> 'YYYY-MM-DD'.
    Without a year, the next occurrence on or after (today - 30 days) is used. Invalid dates -> None."""
    from datetime import date, timedelta
    today = today or now()
    for m in _DATE_RE.finditer(str(text or "")):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        try:
            if y:
                yy = int(y)
                yy += 2000 if yy < 100 else 0
                return date(yy, mo, d).isoformat()
            cand = date(today.year, mo, d)
            if cand < (today - timedelta(days=30)).date():
                cand = date(today.year + 1, mo, d)
            return cand.isoformat()
        except ValueError:
            continue
    return None


TEST_WORDS = ("מבחן", "מבחנים", "בוחן", "בחינה", "בגרות", "מבדק", "מועד ")
CHANGE_WORDS = ("שינוי", "שינויים", "ביטול", "מבוטל", "בוטל", "הוחלף", "החלפה", "מילוי מקום", "העברה",
                "הועבר", "מעבר לחדר", "מתקיים בחדר", "יתקיים בחדר", "הקדמה", "דחייה", "נדחה", "נדחית")


def classify_school_text(text: Any) -> str | None:
    """'test' | 'change' | None, by Hebrew keywords. Tests win over changes (a moved test is still a test)."""
    t = str(text or "")
    if any(w in t for w in TEST_WORDS):
        return "test"
    if any(w in t for w in CHANGE_WORDS):
        return "change"
    return None


def stable_id(prefix: str, *parts: Any) -> str:
    import hashlib
    h = hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]
    return f"{prefix}:{h}"
