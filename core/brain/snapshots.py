"""Connector snapshot cache (SQLite `cache` table), refreshed per Connector.refresh_minutes."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from core.connectors.base import CONNECTORS, Connector
from core.memory.db import Database
from core.security.redact import redact

log = logging.getLogger("jarvis.snapshots")
SNAPSHOT_TIMEOUT_S = 30.0
MAX_SNAPSHOT_CHARS = 8000


class SnapshotCache:
    def __init__(self, db: Database, registry: dict[str, Connector] | None = None) -> None:
        self.db = db
        self.registry = registry if registry is not None else CONNECTORS
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def _key(cid: str) -> str:
        return f"snapshot:{cid}"

    def age_s(self, cid: str) -> float | None:
        hit = self.db.cache_get(self._key(cid))
        return None if hit is None else time.time() - hit[0]

    def is_stale(self, c: Connector) -> bool:
        age = self.age_s(c.id)
        return age is None or age > max(1, c.refresh_minutes) * 60

    async def refresh(self, c: Connector) -> dict[str, Any] | None:
        lock = self._locks.setdefault(c.id, asyncio.Lock())
        async with lock:
            try:
                snap = await asyncio.wait_for(c.snapshot(), SNAPSHOT_TIMEOUT_S)
            except Exception as exc:  # connectors are plug-ins
                log.warning("snapshot %s failed: %s", c.id, redact(f"{type(exc).__name__}: {exc}"))
                return None
            self.db.cache_put(self._key(c.id), snap)
            return snap

    async def get(self, c: Connector) -> dict[str, Any] | None:
        """Fresh-enough snapshot; falls back to the stale cached copy when refresh fails."""
        if self.is_stale(c):
            snap = await self.refresh(c)
            if snap is not None:
                return snap
        hit = self.db.cache_get(self._key(c.id))
        return hit[1] if hit else None

    @staticmethod
    def render(snap: dict[str, Any]) -> str:
        s = json.dumps(snap, ensure_ascii=False, default=str, separators=(",", ":"))
        return s if len(s) <= MAX_SNAPSHOT_CHARS else s[:MAX_SNAPSHOT_CHARS] + "…[truncated]"
