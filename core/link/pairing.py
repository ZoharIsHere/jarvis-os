"""Pair key lifecycle + jarvis://pair URI + FastAPI router."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter

from core.link import crypto
from core.link.settings_util import secret

PAIR_SECRET = "PHONE_PAIR_KEY"


def get_pair_key(create: bool = False) -> bytes | None:
    from core.security.secrets import get_secret, set_secret
    s = get_secret(PAIR_SECRET)
    if s:
        try:
            return crypto.key_from_b64url(s)
        except Exception:
            pass
    if not create:
        return None
    key = crypto.generate_key()
    set_secret(PAIR_SECRET, crypto.key_to_b64url(key))
    return key


def fingerprint(key: bytes) -> str:
    """First 8 hex chars of sha256(raw key). Shown on the PC pair screen and on the phone before it pairs."""
    import hashlib
    return hashlib.sha256(key).hexdigest()[:8]


def build_uri(key: bytes, url: str, anon: str) -> str:
    return f"jarvis://pair?k={crypto.key_to_b64url(key)}&u={quote(url, safe='')}&a={quote(anon, safe='')}"


def current_uri(create: bool = True) -> str | None:
    key = get_pair_key(create=create)
    if key is None:
        return None
    return build_uri(key, secret("SUPABASE_URL") or "", secret("SUPABASE_ANON_KEY") or "")


router = APIRouter()


@router.get("/link/pair")
async def link_pair() -> dict:
    uri = current_uri(create=True)
    ok = bool(secret("SUPABASE_URL") and secret("SUPABASE_ANON_KEY"))
    key = get_pair_key(create=False)
    return {"uri": uri, "configured": ok, "fingerprint": fingerprint(key) if key else None}


@router.post("/link/unpair")
async def link_unpair() -> dict:
    from core.security.secrets import delete_secret
    delete_secret(PAIR_SECRET)
    try:
        from core.link import service
        await service.restart()
    except Exception:
        pass
    return {"ok": True}
