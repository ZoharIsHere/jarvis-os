"""Connector refresh scheduler with idle discipline.

Never polls faster than 30 s. Refreshes only while the app was used within IDLE_WINDOW_S, or for
connectors that opt in with `always_refresh = True` (scheduled policies such as morning wake-up).
When nothing is eligible it sleeps on an event until the next user activity.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from core.app.bus import Bus
from core.brain.snapshots import SnapshotCache
from core.connectors.base import CONNECTORS, Connector

log = logging.getLogger("jarvis.scheduler")

IDLE_WINDOW_S = 2 * 3600
MIN_SLEEP_S = 30.0
MAX_SLEEP_S = 900.0
FAIL_RETRY_S = 300.0
KEEPALIVE_S = 600.0  # connectors exposing `async keepalive() -> dict` are pinged every 10 min
ACTIVITY_EVENTS = ("user.say", "wake", "ui.event", "confirm.response", "settings.set")


class Scheduler:
    def __init__(self, bus: Bus, snapshots: SnapshotCache, *, registry: dict[str, Connector] | None = None,
                 clock: Callable[[], float] = time.time, idle_window_s: float = IDLE_WINDOW_S) -> None:
        self.bus = bus
        self.snapshots = snapshots
        self.registry = registry if registry is not None else CONNECTORS
        self._clock = clock
        self.idle_window_s = idle_window_s
        self.last_activity = clock()
        self._next_try: dict[str, float] = {}
        self._activity = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._ka_task: asyncio.Task | None = None
        self._subs: list[tuple[str, object]] = []

    def touch(self) -> None:
        self.last_activity = self._clock()
        self._activity.set()

    async def _on_activity(self, _data: dict) -> None:
        self.touch()

    def start(self) -> None:
        for ev in ACTIVITY_EVENTS:
            self.bus.subscribe(ev, self._on_activity)
            self._subs.append((ev, self._on_activity))
        self._task = asyncio.get_running_loop().create_task(self._loop())
        self._ka_task = asyncio.get_running_loop().create_task(self._keepalive_loop())

    async def stop(self) -> None:
        for ev, h in self._subs:
            subs = self.bus._subs.get(ev, [])
            if h in subs:
                subs.remove(h)
        self._subs.clear()
        for attr in ("_task", "_ka_task"):
            t = getattr(self, attr)
            if t:
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
                setattr(self, attr, None)

    def _active(self) -> bool:
        return self._clock() - self.last_activity < self.idle_window_s

    def _eligible(self) -> list[Connector]:
        active = self._active()
        return [c for c in self.registry.values() if active or getattr(c, "always_refresh", False)]

    async def tick(self) -> float | None:
        """Refresh what is due. Returns seconds to sleep, or None to wait for activity."""
        now = self._clock()
        eligible = self._eligible()
        wake_in: list[float] = []
        for c in eligible:
            period = max(1, c.refresh_minutes) * 60.0
            age = self.snapshots.age_s(c.id)
            due_at = max(self._next_try.get(c.id, 0.0), now + (period - age) if age is not None else now)
            if due_at <= now:
                snap = await self.snapshots.refresh(c)
                self._next_try[c.id] = self._clock() + (period if snap is not None else min(period, FAIL_RETRY_S))
                if snap is not None:
                    await self.bus.publish("connector.refreshed", {"id": c.id})
                wake_in.append(self._next_try[c.id] - self._clock())
            else:
                wake_in.append(due_at - now)
        if self._active():
            wake_in.append(self.last_activity + self.idle_window_s - now)
        if not eligible:
            return None
        return min(MAX_SLEEP_S, max(MIN_SLEEP_S, min(wake_in))) if wake_in else None

    async def _loop(self) -> None:
        while True:
            try:
                delay = await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler tick failed")
                delay = FAIL_RETRY_S
            self._activity.clear()
            try:
                await asyncio.wait_for(self._activity.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def keepalive_tick(self) -> None:
        """Run every connector's optional `keepalive()` (it decides about time windows itself).
        A returned {"notify": {...}} is published as a toast; connectors guarantee it is sent once."""
        for c in list(self.registry.values()):
            fn = getattr(c, "keepalive", None)
            if fn is None:
                continue
            try:
                res = await fn()
            except Exception:
                log.exception("keepalive failed for %s", c.id)
                continue
            if isinstance(res, dict) and res.get("notify"):
                await self.bus.publish("toast", res["notify"])

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(KEEPALIVE_S)
            await self.keepalive_tick()
