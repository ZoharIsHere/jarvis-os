"""Supabase Realtime Broadcast client (Phoenix protocol v1.0.0) over websockets.

Direction is encoded in the broadcast event name: PC sends EVENT_TO_PHONE and listens for
EVENT_TO_PC; the phone does the opposite. Payload is the encrypted envelope.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import random
from typing import Any, Awaitable, Callable

log = logging.getLogger("jarvis.link.transport")

EVENT_TO_PHONE = "to_phone"
EVENT_TO_PC = "to_pc"
HEARTBEAT_S = 25


def ws_url(supabase_url: str, anon: str) -> str:
    host = supabase_url.rstrip("/")
    host = host.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{host}/realtime/v1/websocket?apikey={anon}&vsn=1.0.0"


def build_join(channel: str, ref: str) -> dict[str, Any]:
    return {"topic": f"realtime:{channel}", "event": "phx_join", "ref": ref, "join_ref": ref,
            "payload": {"config": {"broadcast": {"self": False, "ack": False},
                                   "presence": {"key": ""}, "private": False}}}


def build_heartbeat(ref: str) -> dict[str, Any]:
    return {"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": ref}


def build_broadcast(channel: str, event: str, payload: dict[str, Any], ref: str) -> dict[str, Any]:
    return {"topic": f"realtime:{channel}", "event": "broadcast", "ref": ref,
            "payload": {"type": "broadcast", "event": event, "payload": payload}}


def parse_incoming(raw: str | bytes, channel: str) -> tuple[str, dict[str, Any]] | None:
    """Return (broadcast_event, envelope) for broadcast frames on our channel, else None."""
    try:
        f = json.loads(raw)
    except Exception:
        return None
    if not isinstance(f, dict) or f.get("event") != "broadcast" or f.get("topic") != f"realtime:{channel}":
        return None
    p = f.get("payload") or {}
    inner = p.get("payload")
    if not isinstance(inner, dict) or "n" not in inner or "c" not in inner:
        return None
    return str(p.get("event", "")), inner


def backoff_delays(base: float = 1.0, cap: float = 60.0):
    n = 0
    while True:
        yield min(cap, base * (2 ** n)) * (0.75 + random.random() * 0.5)
        n += 1


OnEnvelope = Callable[[dict[str, Any]], Awaitable[None]]


class Transport:
    def __init__(self, supabase_url: str, anon_key: str, channel: str, on_envelope: OnEnvelope,
                 connect: Callable[..., Any] | None = None, send_event: str = EVENT_TO_PHONE,
                 recv_event: str = EVENT_TO_PC, heartbeat_s: float = HEARTBEAT_S) -> None:
        self.url = ws_url(supabase_url, anon_key)
        self.channel = channel
        self.on_envelope = on_envelope
        self._connect = connect
        self.send_event = send_event
        self.recv_event = recv_event
        self.heartbeat_s = heartbeat_s
        self._refs = itertools.count(1)
        self._ws: Any = None
        self._task: asyncio.Task | None = None
        self.connected = asyncio.Event()

    def _ref(self) -> str:
        return str(next(self._refs))

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        t, self._task = self._task, None
        if t:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self.connected.clear()

    async def send(self, envelope: dict[str, Any]) -> bool:
        ws = self._ws
        if ws is None or not self.connected.is_set():
            return False
        try:
            await ws.send(json.dumps(build_broadcast(self.channel, self.send_event, envelope, self._ref())))
            return True
        except Exception as e:
            log.warning("send failed: %s", type(e).__name__)
            return False

    async def _run(self) -> None:
        connect = self._connect
        if connect is None:
            import websockets  # lazy
            connect = websockets.connect
        delays = backoff_delays()
        while True:
            try:
                async with connect(self.url, ping_interval=None, max_size=1_000_000) as ws:
                    self._ws = ws
                    await ws.send(json.dumps(build_join(self.channel, self._ref())))
                    self.connected.set()
                    delays = backoff_delays()
                    hb = asyncio.create_task(self._heartbeat(ws))
                    try:
                        async for raw in ws:
                            parsed = parse_incoming(raw, self.channel)
                            if parsed and parsed[0] == self.recv_event:
                                try:
                                    await self.on_envelope(parsed[1])
                                except Exception:
                                    log.exception("envelope handler failed")
                    finally:
                        hb.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.info("link disconnected: %s", type(e).__name__)
            finally:
                self._ws = None
                self.connected.clear()
            await asyncio.sleep(next(delays))

    async def _heartbeat(self, ws: Any) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_s)
            await ws.send(json.dumps(build_heartbeat(self._ref())))
