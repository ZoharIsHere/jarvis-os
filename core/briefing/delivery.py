"""Encrypt the brief with the phone pair key and drop it in Supabase (ciphertext only)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from typing import Any

import httpx

log = logging.getLogger("jarvis.briefing.delivery")
MAX_ENV_BYTES = 512 * 1024
RETRIES = 2
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


def drop_channel(pair_key: bytes) -> str:
    """hex(sha256(b"brief:" + pair_key))[:40]"""
    return hashlib.sha256(b"brief:" + pair_key).hexdigest()[:40]


def seal(brief: dict[str, Any], pair_key: bytes, *, ts: float | None = None, msg_id: str | None = None) -> dict[str, str]:
    from core.link.crypto import Codec
    return Codec(pair_key).seal("brief", brief, msg_id=msg_id or str(uuid.uuid4()), ts=ts)


async def deliver(brief: dict[str, Any], *, http: httpx.AsyncClient | None = None, sleep=asyncio.sleep) -> bool:
    """True when the drop was accepted. Never raises; never logs contents or keys."""
    try:
        from core.link import pairing
        from core.link.settings_util import secret
        key = pairing.get_pair_key(create=False)
        url, anon = secret("SUPABASE_URL"), secret("SUPABASE_ANON_KEY")
        if key is None or not url or not anon:
            log.info("brief not delivered: phone not paired or backend not configured")
            return False
        env = seal(brief, key)
        if len(json.dumps(env)) > MAX_ENV_BYTES:
            log.warning("brief not delivered: envelope exceeds %d bytes", MAX_ENV_BYTES)
            return False
        endpoint = url.rstrip("/") + "/rest/v1/rpc/brief_put"
        headers = {"apikey": anon, "Authorization": f"Bearer {anon}", "Content-Type": "application/json"}
        payload = {"p_channel": drop_channel(key), "p_env": env}
    except Exception as exc:  # noqa: BLE001
        log.warning("brief delivery setup failed: %s", type(exc).__name__)
        return False
    own = http is None
    client = http or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        for attempt in range(RETRIES + 1):
            try:
                r = await client.post(endpoint, json=payload, headers=headers)
                if r.status_code < 300:
                    return True
                if r.status_code < 500 and r.status_code != 429:
                    log.warning("brief_put rejected: HTTP %s", r.status_code)
                    return False
                log.info("brief_put HTTP %s (attempt %d)", r.status_code, attempt + 1)
            except httpx.HTTPError as exc:
                log.info("brief_put failed: %s (attempt %d)", type(exc).__name__, attempt + 1)
            if attempt < RETRIES:
                await sleep(2.0 * (attempt + 1))
        return False
    finally:
        if own:
            await client.aclose()
