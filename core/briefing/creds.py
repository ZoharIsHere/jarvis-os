"""creds.sync payload for the phone (docs/BRIEF.md 5.2). Values never leave this module except inside the payload
that goes over the E2E link: no logging, no audit of values."""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

log = logging.getLogger("jarvis.briefing.creds")
GARMIN_FILES = (("oauth1", "oauth1_token.json"), ("oauth2", "oauth2_token.json"))


def canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def payload_hash(payload: dict[str, Any]) -> str:
    """sha256 of the canonical JSON of the payload without `hash`."""
    return hashlib.sha256(canonical({k: v for k, v in payload.items() if k != "hash"})).hexdigest()


def _garmin() -> dict[str, Any] | None:
    from core.connectors import _util as U
    d = U.data_dir("garmin")
    out: dict[str, Any] = {}
    for key, fname in GARMIN_FILES:
        try:
            v = json.loads((d / fname).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(v, dict):
            return None
        out[key] = v
    return out


def build_payload() -> dict[str, Any] | None:
    """The creds.sync message (with `hash`), or None when nothing is configured."""
    from core.connectors.calendar import CalendarConnector
    from core.security.secrets import get_secret
    p: dict[str, Any] = {"v": 1}
    try:
        g = _garmin()
    except Exception as exc:  # noqa: BLE001
        log.info("garmin tokens unreadable: %s", type(exc).__name__)
        g = None
    if g:
        p["garmin"] = g
    addr, pw = get_secret("GMAIL_ADDRESS"), get_secret("GMAIL_APP_PASSWORD")
    if addr and pw:
        p["gmail"] = {"address": addr, "app_password": pw}
    urls = CalendarConnector.urls()
    if urls:
        p["calendar"] = {"ics": urls}
    if len(p) == 1:
        return None
    p["hash"] = payload_hash(p)
    return p


def sections(payload: dict[str, Any]) -> list[str]:
    return [k for k in ("garmin", "gmail", "calendar") if k in payload]
