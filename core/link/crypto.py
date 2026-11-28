"""Envelope crypto for the phone link (CONTRACT section 7).

Wire format: {"n": b64(nonce 24B), "c": b64(secretbox ciphertext)}; plaintext is JSON
{"type","data","ts","id"} with ts = unix epoch seconds. Standard base64 (padded) for n and c.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable

MAX_SKEW_S = 120
KEY_BYTES = 32


class EnvelopeError(Exception):
    """Raised for any message that must be dropped."""


@dataclass
class Message:
    type: str
    data: dict[str, Any]
    ts: float
    id: str


def _box():
    import nacl.secret  # lazy
    return nacl.secret


def generate_key() -> bytes:
    import nacl.utils
    return nacl.utils.random(KEY_BYTES)


def key_to_b64url(key: bytes) -> str:
    return base64.urlsafe_b64encode(key).decode().rstrip("=")


def key_from_b64url(s: str) -> bytes:
    key = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    if len(key) != KEY_BYTES:
        raise EnvelopeError("bad key length")
    return key


def channel_name(key: bytes) -> str:
    """hex(sha256(pair_key))[:32]"""
    return hashlib.sha256(key).hexdigest()[:32]


class ReplayCache:
    """Remembers message ids for a bit longer than the freshness window."""

    def __init__(self, ttl_s: float = MAX_SKEW_S * 2, max_items: int = 4096) -> None:
        self.ttl = ttl_s
        self.max = max_items
        self._seen: "OrderedDict[str, float]" = OrderedDict()

    def check_and_add(self, mid: str, now: float) -> bool:
        """True if new (and records it); False if replayed."""
        self._gc(now)
        if mid in self._seen:
            return False
        self._seen[mid] = now
        while len(self._seen) > self.max:
            self._seen.popitem(last=False)
        return True

    def _gc(self, now: float) -> None:
        while self._seen:
            k, t = next(iter(self._seen.items()))
            if now - t > self.ttl:
                self._seen.popitem(last=False)
            else:
                break


class Codec:
    def __init__(self, key: bytes, clock: Callable[[], float] = time.time) -> None:
        if len(key) != KEY_BYTES:
            raise ValueError("pair key must be 32 bytes")
        self._box = _box().SecretBox(key)
        self._clock = clock
        self.replay = ReplayCache()

    def seal(self, type_: str, data: dict[str, Any] | None = None, *, msg_id: str | None = None,
             ts: float | None = None) -> dict[str, str]:
        mid = msg_id or uuid.uuid4().hex
        plain = json.dumps({"type": type_, "data": data or {}, "ts": int(ts if ts is not None else self._clock()),
                            "id": mid}, separators=(",", ":"), ensure_ascii=False).encode()
        nonce = __import__("nacl.utils", fromlist=["random"]).random(_box().SecretBox.NONCE_SIZE)
        enc = self._box.encrypt(plain, nonce)  # EncryptedMessage: nonce + ciphertext
        self.replay.check_and_add(mid, self._clock())  # never accept our own messages back
        return {"n": base64.b64encode(nonce).decode(), "c": base64.b64encode(enc.ciphertext).decode()}

    def open(self, env: dict[str, Any]) -> Message:
        try:
            nonce = base64.b64decode(env["n"], validate=True)
            cipher = base64.b64decode(env["c"], validate=True)
            if len(nonce) != _box().SecretBox.NONCE_SIZE:
                raise EnvelopeError("bad nonce")
            plain = self._box.decrypt(cipher, nonce)
            obj = json.loads(plain.decode())
            msg = Message(str(obj["type"]), dict(obj.get("data") or {}), float(obj["ts"]), str(obj["id"]))
        except EnvelopeError:
            raise
        except Exception as e:  # tamper, wrong key, malformed
            raise EnvelopeError(f"invalid envelope: {type(e).__name__}") from None
        now = self._clock()
        if abs(now - msg.ts) > MAX_SKEW_S:
            raise EnvelopeError("stale message")
        if not self.replay.check_and_add(msg.id, now):
            raise EnvelopeError("replayed message")
        return msg
