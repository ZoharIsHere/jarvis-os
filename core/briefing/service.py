"""Brief service: build + store + publish + deliver, scheduling, link hook, and the brief_rebuild tool."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from core.app.bus import Bus
from core.briefing import checks, compiler, delivery, store
from core.briefing.compiler import Context
from core.memory.db import Database
from core.tools.registry import Tier, tool

log = logging.getLogger("jarvis.briefing")
TZ = ZoneInfo("Asia/Jerusalem")
DAILY_AT = (1, 30)
STALE_HOURS = 18.0
START_DELAY_S = 30.0
RETRY_S = 1800.0
MAX_NAP_S = 900.0


def last_due(now: datetime) -> datetime:
    """Most recent 01:30 local at or before now."""
    t = now.replace(hour=DAILY_AT[0], minute=DAILY_AT[1], second=0, microsecond=0)
    return t if t <= now else t - timedelta(days=1)


class BriefService:
    def __init__(self, db: Database, bus: Bus, *, router: Any = None, snapshots: Any = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(TZ), http: Any = None) -> None:
        self.db, self.bus, self.router, self.snapshots, self.clock, self.http = db, bus, router, snapshots, clock, http
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._build_task: asyncio.Task | None = None
        self._orig_handle: Any = None
        store.ensure(db)

    # ---- context ---------------------------------------------------------
    def context(self) -> Context:
        snaps = None
        if self.snapshots is not None:
            from core.connectors.base import CONNECTORS

            async def snaps(cid: str):  # noqa: ANN202
                return await self.snapshots.get(CONNECTORS[cid])

        llm = None
        if self.router is not None:
            async def llm(messages: list[dict[str, Any]]) -> str:  # local only: private data is in the prompt
                return (await self.router.chat(messages, [], private=True)).text

        def state_get(k: str) -> Any:
            hit = self.db.cache_get(k)
            return hit[1] if hit else None

        return Context(snapshots=snaps, llm=llm, settings=lambda k, d=None: self.db.get_setting(k, d),
                       state_get=state_get, state_put=self.db.cache_put, router=self.router,
                       issue_for=lambda now: store.issue_for(self.db, now))

    # ---- build -----------------------------------------------------------
    async def build_now(self, *, deliver: bool = True) -> dict[str, Any]:
        async with self._lock:
            now = self.clock()
            brief = await compiler.build_brief(now, ctx=self.context())
            store.save(self.db, brief)
        await self.bus.publish("brief.ready", {"issue": brief["issue"]})
        if deliver:
            try:
                if await delivery.deliver(brief, http=self.http):
                    from core.link.service import get_service
                    await get_service().send("brief.ready", {"issue": brief["issue"]})
            except Exception as exc:  # noqa: BLE001
                log.warning("brief delivery failed: %s", type(exc).__name__)
        return brief

    def rebuild_in_background(self) -> bool:
        """False when a build is already running."""
        if self._build_task and not self._build_task.done():
            return False
        self._build_task = asyncio.get_running_loop().create_task(self._safe_build())
        return True

    async def _safe_build(self) -> bool:
        try:
            await self.build_now()
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("brief build failed: %s", type(exc).__name__)
            return False

    # ---- schedule --------------------------------------------------------
    def is_due(self, now: datetime, *, startup: bool = False) -> bool:
        r = store.latest_row(self.db)
        if r is None:
            return True
        try:
            gen = datetime.fromisoformat(r[1])
        except ValueError:
            return True
        gen = gen.replace(tzinfo=TZ) if gen.tzinfo is None else gen
        if startup and (now - gen) > timedelta(hours=STALE_HOURS):
            return True
        return gen < last_due(now)  # the 01:30 slot passed since the last brief (also catches a sleeping PC)

    async def _loop(self) -> None:
        await asyncio.sleep(START_DELAY_S)
        first = True
        while True:
            now = self.clock()
            if self.is_due(now, startup=first):
                ok = await self._safe_build()
                first = False
                if not ok:
                    await asyncio.sleep(RETRY_S)
                    continue
            first = False
            nxt = last_due(now) + timedelta(days=1)
            await asyncio.sleep(min(MAX_NAP_S, max(30.0, (nxt - self.clock()).total_seconds())))

    def start(self) -> None:
        self._hook_link()
        self.bus.subscribe("ui.event", self.on_ui_event)
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        for t in (self._task, self._build_task):
            if t:
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
        self._task = self._build_task = None
        subs = self.bus._subs.get("ui.event", [])
        if self.on_ui_event in subs:
            subs.remove(self.on_ui_event)
        self._unhook_link()

    # ---- phone link hook ---------------------------------------------------
    def _hook_link(self) -> None:
        """LinkService.handle ignores unknown types; wrap it so `brief.check` reaches us (see report)."""
        try:
            from core.link.service import get_service
            svc = get_service()
        except Exception:  # noqa: BLE001
            return
        if self._orig_handle is not None:
            return
        orig = svc.handle
        me = self

        async def handle(msg: Any) -> None:
            if getattr(msg, "type", None) == "brief.check":
                await me.on_check(msg.data)
                return
            await orig(msg)

        self._orig_handle = orig
        svc.handle = handle  # type: ignore[method-assign]

    def _unhook_link(self) -> None:
        if self._orig_handle is None:
            return
        try:
            from core.link.service import get_service
            get_service().handle = self._orig_handle  # type: ignore[method-assign]
        except Exception:  # noqa: BLE001
            pass
        self._orig_handle = None

    async def on_ui_event(self, ev: dict[str, Any]) -> None:
        """HUD tick: ui.event {panel_id: "brief", action: "check", payload: {item_id, done}}."""
        if ev.get("panel_id") == "brief" and ev.get("action") == "check":
            p = ev.get("payload")
            await self.on_check(p if isinstance(p, dict) else {}, caller="hud")

    async def on_check(self, data: dict[str, Any], caller: str = "phone") -> dict[str, Any]:
        try:
            return await checks.handle_check(self.db, data if isinstance(data, dict) else {}, caller=caller)
        except Exception as exc:  # noqa: BLE001
            log.warning("brief.check failed: %s", type(exc).__name__)
            return {"ok": False, "error": "failed"}


_service: BriefService | None = None


def attach(db: Database, bus: Bus, **kw: Any) -> BriefService:
    global _service
    _service = BriefService(db, bus, **kw)
    return _service


def get_service() -> BriefService | None:
    return _service


@tool(name="brief_rebuild", tier=Tier.SAFE, private=False, tags=["brief"],
      description="Rebuild today's morning brief now (runs in the background; brief.ready is published when done).",
      schema={"type": "object", "properties": {}})
async def brief_rebuild(**_: Any) -> dict[str, Any]:
    svc = get_service()
    if svc is None:
        return {"ok": False, "error": "brief service not running"}
    started = svc.rebuild_in_background()
    return {"ok": True, "started": started, "running": not started}
