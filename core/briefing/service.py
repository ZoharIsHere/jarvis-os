"""Brief service: build + store + publish + deliver, scheduling, link hook, and the brief_rebuild tool."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from core.app.bus import Bus
from core.briefing import checks, compiler, creds, delivery, store
from core.briefing.compiler import Context
from core.memory.db import Database
from core.tools.registry import Tier, tool

log = logging.getLogger("jarvis.briefing")
TZ = ZoneInfo("Asia/Jerusalem")
BUILD_DEFAULT, REBUILD_DEFAULT = "19:45", "20:45"
START_DELAY_S = 30.0
RETRY_S = 1800.0
MAX_NAP_S = 900.0
LINK_POLL_S = 10.0
ACK_KEY = "brief:creds_acked"


def parse_hhmm(v: Any, default: str) -> tuple[int, int]:
    import re
    m = re.fullmatch(r"\s*([01]?\d|2[0-3]):([0-5]\d)\s*", str(v or ""))
    if not m:
        m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", default)
    return int(m.group(1)), int(m.group(2))


def slots_around(now: datetime, slots: list[tuple[int, int]]) -> list[datetime]:
    """Build slots (sorted) for yesterday, today and tomorrow."""
    out = []
    for dd in (-1, 0, 1):
        day = now + timedelta(days=dd)
        out += [day.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in slots]
    return sorted(out)


def last_due(now: datetime, slots: list[tuple[int, int]] | None = None) -> datetime:
    """Most recent build slot (19:45 / 20:45 by default) at or before now."""
    return max(t for t in slots_around(now, slots or [parse_hhmm(None, BUILD_DEFAULT), parse_hhmm(None, REBUILD_DEFAULT)])
               if t <= now)


def next_due(now: datetime, slots: list[tuple[int, int]] | None = None) -> datetime:
    return min(t for t in slots_around(now, slots or [parse_hhmm(None, BUILD_DEFAULT), parse_hhmm(None, REBUILD_DEFAULT)])
               if t > now)


class BriefService:
    def __init__(self, db: Database, bus: Bus, *, router: Any = None, snapshots: Any = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(TZ), http: Any = None) -> None:
        self.db, self.bus, self.router, self.snapshots, self.clock, self.http = db, bus, router, snapshots, clock, http
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._build_task: asyncio.Task | None = None
        self._link_task: asyncio.Task | None = None
        self._link_up = False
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
        await self.sync_creds("build")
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
    def slots(self) -> list[tuple[int, int]]:
        get = self.db.get_setting
        return sorted({parse_hhmm(get("brief_build_time", BUILD_DEFAULT), BUILD_DEFAULT),
                       parse_hhmm(get("brief_rebuild_time", REBUILD_DEFAULT), REBUILD_DEFAULT)})

    def is_due(self, now: datetime, *, startup: bool = False, since: datetime | None = None) -> bool:
        """startup: no brief exists for the morning this build would target. Otherwise: a build slot passed since the
        last brief (and, with `since`, since the loop started, so slots missed while the PC was off are not replayed)."""
        r = store.latest_row(self.db)
        if startup:
            return r is None or r[2].get("for_date") != compiler.target_date(now).isoformat()
        if r is None:
            return True
        try:
            gen = datetime.fromisoformat(r[1])
        except ValueError:
            return True
        gen = gen.replace(tzinfo=TZ) if gen.tzinfo is None else gen
        due = last_due(now, self.slots())
        return gen < due and (since is None or due > since)

    async def _loop(self) -> None:
        await asyncio.sleep(START_DELAY_S)
        started = self.clock()
        first = True
        while True:
            now = self.clock()
            if self.is_due(now, startup=True) if first else self.is_due(now, since=started):
                ok = await self._safe_build()
                first = False
                if not ok:
                    await asyncio.sleep(RETRY_S)
                    continue
            first = False
            nxt = next_due(now, self.slots())
            await asyncio.sleep(min(MAX_NAP_S, max(30.0, (nxt - self.clock()).total_seconds())))

    # ---- creds.sync (docs/BRIEF.md 5.2) ----------------------------------
    def acked_hash(self) -> str | None:
        hit = self.db.cache_get(ACK_KEY)
        return hit[1] if hit and isinstance(hit[1], str) else None

    async def sync_creds(self, reason: str = "build") -> bool:
        """Send creds.sync unless the phone already acked this exact hash. Values are never logged or audited."""
        try:
            payload = creds.build_payload()
            if payload is None or payload["hash"] == self.acked_hash():
                return False
            from core.link.service import get_service
            if not await get_service().send("creds.sync", payload):
                return False
            self.db.audit("creds.sync", "sent", tier="safe", caller="brief", provenance=reason,
                          args=json.dumps({"sections": creds.sections(payload)}))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("creds.sync failed: %s", type(exc).__name__)
            return False

    def on_creds_ack(self, data: Any) -> bool:
        h = data.get("hash") if isinstance(data, dict) else None
        if not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h):
            return False
        self.db.cache_put(ACK_KEY, h)
        return True

    async def link_tick(self) -> None:
        """Rising edge of the relay connection -> creds.sync (once per connect)."""
        try:
            from core.link.service import get_service
            tr = get_service().transport
            up = bool(tr and tr.connected.is_set())
        except Exception:  # noqa: BLE001
            up = False
        was, self._link_up = self._link_up, up
        if up and not was:
            await self.sync_creds("link-connect")

    async def _link_loop(self) -> None:
        while True:
            await self.link_tick()
            await asyncio.sleep(LINK_POLL_S)

    def start(self) -> None:
        self._hook_link()
        self.bus.subscribe("ui.event", self.on_ui_event)
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())
        if self._link_task is None:
            self._link_task = asyncio.get_running_loop().create_task(self._link_loop())

    async def stop(self) -> None:
        for t in (self._task, self._build_task, self._link_task):
            if t:
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
        self._task = self._build_task = self._link_task = None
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
            t = getattr(msg, "type", None)
            if t == "brief.check":
                await me.on_check(msg.data)
                return
            if t == "creds.ack":
                me.on_creds_ack(msg.data)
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
