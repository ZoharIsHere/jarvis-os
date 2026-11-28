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
