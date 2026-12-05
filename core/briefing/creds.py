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


MIN_TOKEN_HOURS = 14  # the 20:45 token must still be valid at 06:30 and a little after


def _jwt_exp(token: str) -> float | None:
    import base64
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        exp = json.loads(base64.urlsafe_b64decode(seg)).get("exp")
        return float(exp) if exp is not None else None
    except Exception:  # noqa: BLE001
        return None


def _refresh_di(tokdir: Any) -> None:
    """Refresh the DI access token on the PC (the PC is the only device that ever uses the refresh token)."""
    from core.connectors import garmin as G
    api = G.garmin._login_sync(None, None)
    api.client._refresh_di_token()
    G._save_tokens(api, tokdir)


def _garmin(now: float | None = None) -> dict[str, Any] | None:
    """Garmin section of creds.sync.

    garminconnect >= 0.3 (DI tokens, garmin_tokens.json): only the access token and its expiry are sent; the
    refresh token stays on the PC, so the phone can never rotate it away. The PC refreshes first when fewer than
    MIN_TOKEN_HOURS remain. Older garth token files (oauth1/oauth2) are sent as they are.
    """
    import time
    from core.connectors import _util as U
    d = U.data_dir("garmin")
    now = time.time() if now is None else now
    di = d / "garmin_tokens.json"
    if di.is_file():
        try:
            t = json.loads(di.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        tok = t.get("di_token") if isinstance(t, dict) else None
        if not tok:
            return None
        exp = _jwt_exp(tok)
        if exp is None or exp - now < MIN_TOKEN_HOURS * 3600:
            try:
                _refresh_di(d)
                t = json.loads(di.read_text("utf-8"))
                tok = t.get("di_token") or tok
                exp = _jwt_exp(tok)
            except Exception as exc:  # noqa: BLE001
                log.info("garmin token refresh before sync failed: %s", type(exc).__name__)
        if exp is not None and exp <= now:
            return None
        return {"di_token": tok, "exp": int(exp) if exp else None}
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
