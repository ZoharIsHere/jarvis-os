"""Phone link service: transport + crypto + bus bridge + tools + policy loops."""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

from core.app.bus import bus
from core.link import crypto, pairing, policy
from core.link.settings_util import get_setting, secret
from core.link.transport import Transport
from core.tools.registry import Tier, tool

log = logging.getLogger("jarvis.link")
PHONE_RE = re.compile(r"\+?[0-9]{3,15}")  # use fullmatch (no trailing-newline slack)
PHONE_SCHEMA_PATTERN = r"^\+?[0-9]{3,15}$"


class LinkService:
    def __init__(self, clock: Callable[[], datetime] = datetime.now) -> None:
        self.clock = clock
        self.codec: crypto.Codec | None = None
        self.transport: Transport | None = None
        self.status: dict[str, Any] = {}
        self.status_at: datetime | None = None
        self.last_unlock: datetime | None = None
        self.wake = policy.WakeTracker()
        self.focus = policy.FocusTracker()
        self.reminded: set[str] = set()
        self.pending_say = 0
        self.call_waiters: dict[str, asyncio.Future] = {}
        self._tasks: list[asyncio.Task] = []
        self.transport_factory = Transport

    # -- lifecycle -------------------------------------------------------------
    async def start(self) -> None:
        bus.subscribe("assistant.done", self._on_assistant_done)
        key = pairing.get_pair_key(create=False)
        url, anon = secret("SUPABASE_URL"), secret("SUPABASE_ANON_KEY")
        if key is None or not url or not anon:
            log.info("phone link idle (not paired or backend not configured)")
            return
        self.codec = crypto.Codec(key)
        self.transport = self.transport_factory(url, anon, crypto.channel_name(key), self._on_envelope)
        await self.transport.start()
        self._tasks = [asyncio.create_task(self._policy_loop()), asyncio.create_task(self._evening_loop())]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._tasks = []
        if self.transport:
            await self.transport.stop()
        self.transport = None
        self.codec = None

    # -- messaging -------------------------------------------------------------
    async def send(self, type_: str, data: dict[str, Any]) -> bool:
        if not self.codec or not self.transport:
            return False
        return await self.transport.send(self.codec.seal(type_, data))

    async def _on_envelope(self, env: dict[str, Any]) -> None:
        assert self.codec
        try:
            msg = self.codec.open(env)
        except crypto.EnvelopeError as e:
            log.info("dropped message: %s", e)
            return
        await self.handle(msg)

    async def handle(self, msg: crypto.Message) -> None:
        d = msg.data
        if msg.type == "user.say":
            text = str(d.get("text", "")).strip()
            if text:
                self.pending_say += 1
                await bus.publish("user.say", {"text": text, "source": "phone"})
        elif msg.type == "status":
            self.status = d
            self.status_at = self.clock()
            iso = d.get("last_unlock_iso")
            if iso:
                try:
                    self.last_unlock = _naive(datetime.fromisoformat(str(iso).replace("Z", "+00:00")))
                except ValueError:
                    pass
            await bus.publish("phone.status", d)
        elif msg.type == "alarm.dismissed":
            at = self.clock()
            if str(d.get("id", "")).startswith("wake"):
                self.wake.dismissed(at)
            await bus.publish("phone.alarm_dismissed", d)
        elif msg.type == "call.result":
            fut = self.call_waiters.pop(str(d.get("id", "")), None)
            if fut and not fut.done():
                fut.set_result(d)
            await bus.publish("phone.call_result", d)

    async def _on_assistant_done(self, data: dict[str, Any]) -> None:
        if self.pending_say <= 0:
            return
        self.pending_say -= 1
        text = str(data.get("text", "")).strip()
        if text:
            await self.send("say", {"text": text})

    # -- policy loops ----------------------------------------------------------
    async def _snapshot(self, cid: str) -> dict[str, Any] | None:
        try:
            from core.connectors.base import CONNECTORS
            c = CONNECTORS.get(cid)
            return await c.snapshot() if c else None
        except Exception:
            return None

    async def _events(self) -> list[dict[str, Any]]:
        ev: list[dict[str, Any]] = []
        for cid in ("calendar", "mashov"):
            ev += policy.extract_events(await self._snapshot(cid))
        return sorted(ev, key=lambda e: e["start"])

    async def _focus_active(self) -> bool:
        if str(get_setting("focus_mode", "")).lower() in ("1", "true", "on", "yes"):
            return True
        try:
            from core.connectors import calendar as cal  # type: ignore
            fn = getattr(cal, "calendar_focus_blocks_now", None)
            if fn:
                r = fn()
                if asyncio.iscoroutine(r):
                    r = await r
                if isinstance(r, dict):
                    r = r.get("active") if r.get("ok", True) else False
                return bool(r)
        except Exception:
            pass
        return False

    async def plan_tomorrow(self) -> dict[str, Any] | None:
        day = (self.clock() + timedelta(days=1)).date()
        res = policy.compute_wake_time(
            day, await self._events(),
            buffer_min=int(get_setting("wake_buffer_min", policy.DEFAULT_WAKE_BUFFER_MIN)),
            latest_wake=str(get_setting("latest_wake", policy.DEFAULT_LATEST_WAKE)))
        if res is None:
            return None
        at, reason = res
        data = {"id": f"wake-{day.isoformat()}", "at_iso": at.isoformat(), "label": f"Wake-up: {reason}", "kind": "wake"}
        await self.send("alarm.set", data)
        return data

    async def _evening_loop(self) -> None:
        while True:
            now = self.clock()
            await asyncio.sleep(max(1.0, (policy.next_plan_time(now) - now).total_seconds()))
            try:
                await self.plan_tomorrow()
            except Exception:
                log.exception("evening planning failed")

    async def tick(self) -> None:
        now = self.clock()
        act = self.wake.tick(now, self.last_unlock)
        if act:
            await self.send("wake.now", {"reason": act["reason"]})
        fresh = self.status_at is not None and (now - self.status_at).total_seconds() < 180
        if fresh:
            for a in self.focus.update(now, focus_active=await self._focus_active(),
                                       screen_on=bool(self.status.get("screen_on")),
                                       foreground=self.status.get("foreground_app")):
                if a["action"] == "focus.nudge":
                    await self.send("focus.nudge", {"text": a["text"]})
                else:
                    await bus.publish("toast", {"level": "warn", "text": "Focus violation: phone is in a distracting app during a focus block."})
                    await bus.publish("focus.violation", a)
        if get_setting("event_reminders", "1") not in ("0", "false", "off"):
            for e in policy.due_event_reminders(now, await self._events(), self.reminded):
                self.reminded.add(e["key"])
                await self.send("notify", {"title": "Coming up", "text": f"{e['title']} in {e['minutes']} min, sir."})

    async def _policy_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                await self.tick()
            except Exception:
                log.exception("policy tick failed")


def _naive(dt: datetime) -> datetime:
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


_svc = LinkService()


def get_service() -> LinkService:
    return _svc


async def start() -> None:
    await _svc.start()


async def stop() -> None:
    await _svc.stop()


async def restart() -> None:
    await _svc.stop()
    await _svc.start()


router = pairing.router  # mounted by BRAIN (see docs/CHANGE_REQUESTS.md)


# ---------------------------------------------------------------------- tools
async def _need_link() -> dict[str, Any] | None:
    if not _svc.transport:
        return {"ok": False, "error": "phone not paired or link backend not configured"}
    return None


def _res(sent: bool, **extra: Any) -> dict[str, Any]:
    return {"ok": sent, **extra} if sent else {"ok": False, "error": "phone offline (not connected to relay)", **extra}


@tool(name="phone_set_alarm", tier=Tier.SAFE, tags=["link"],
      description="Set an alarm on the user's phone. at_iso is a local ISO datetime.",
      schema={"type": "object", "required": ["at_iso"], "properties": {
          "at_iso": {"type": "string"}, "label": {"type": "string"},
          "kind": {"type": "string", "enum": ["wake", "event", "focus"]}, "id": {"type": "string"}}})
async def phone_set_alarm(at_iso: str, label: str = "", kind: str = "event", id: str | None = None, **_: Any) -> dict:
    if (e := await _need_link()):
        return e
    aid = id or f"{kind}-{uuid.uuid4().hex[:8]}"
    return _res(await _svc.send("alarm.set", {"id": aid, "at_iso": at_iso, "label": label, "kind": kind}), id=aid)


@tool(name="phone_cancel_alarm", tier=Tier.SAFE, tags=["link"], description="Cancel a phone alarm by id.",
      schema={"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}})
async def phone_cancel_alarm(id: str, **_: Any) -> dict:
    if (e := await _need_link()):
        return e
    return _res(await _svc.send("alarm.cancel", {"id": id}))


@tool(name="phone_wake_now", tier=Tier.SAFE, tags=["link"],
      description="Trigger an escalating alarm on the phone right now until dismissed.",
      schema={"type": "object", "properties": {"reason": {"type": "string"}}})
async def phone_wake_now(reason: str = "Wake up, sir.", **_: Any) -> dict:
    if (e := await _need_link()):
        return e
    return _res(await _svc.send("wake.now", {"reason": reason}))


@tool(name="phone_notify", tier=Tier.SAFE, tags=["link"], description="Show a notification on the phone.",
      schema={"type": "object", "required": ["text"], "properties": {"title": {"type": "string"}, "text": {"type": "string"}}})
async def phone_notify(text: str, title: str = "JARVIS", **_: Any) -> dict:
    if (e := await _need_link()):
        return e
    return _res(await _svc.send("notify", {"title": title, "text": text}))


@tool(name="phone_focus_nudge", tier=Tier.SAFE, tags=["link"],
      description="Send a high-priority focus nudge to the phone.",
      schema={"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}})
async def phone_focus_nudge(text: str, **_: Any) -> dict:
    if (e := await _need_link()):
        return e
    return _res(await _svc.send("focus.nudge", {"text": text}))


def _call_summary(a: dict[str, Any]) -> str:
    return f"Call {a.get('name') or 'unknown'} at {a.get('number', '?')} from the phone. Reason: {a.get('reason') or 'not given'}"


@tool(name="phone_call", tier=Tier.CONFIRM, tags=["link"], summary=_call_summary,
      description="Ask the phone to place a call. The phone still shows its own confirm screen.",
      schema={"type": "object", "required": ["number"], "properties": {
          "number": {"type": "string", "pattern": PHONE_SCHEMA_PATTERN}, "name": {"type": "string"},
          "reason": {"type": "string"}}})
async def phone_call(number: str, name: str = "", reason: str = "", **_: Any) -> dict:
    if not isinstance(number, str) or not PHONE_RE.fullmatch(number):
        return {"ok": False, "error": "invalid phone number (digits with optional leading +, 3-15 digits)"}
    if (e := await _need_link()):
        return e
    cid = uuid.uuid4().hex[:8]
    return _res(await _svc.send("call.request", {"id": cid, "number": number, "name": name, "reason": reason}), id=cid)


@tool(name="phone_status", tier=Tier.SAFE, tags=["link"], description="Latest status reported by the phone.",
      schema={"type": "object", "properties": {}})
async def phone_status(**_: Any) -> dict:
    connected = bool(_svc.transport and _svc.transport.connected.is_set())
    return {"ok": True, "paired": pairing.get_pair_key() is not None, "connected": connected,
            "status": _svc.status, "reported_at": _svc.status_at.isoformat() if _svc.status_at else None}
