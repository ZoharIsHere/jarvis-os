"""FastAPI app: token-authenticated REST + WebSocket bridged to the internal bus (CONTRACT §3)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets as pysecrets
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.app import plugins as plugin_mod
from core.app.bus import Bus, bus as global_bus
from core.app.scheduler import Scheduler
from core.app.version import VERSION
from core.brain.agent import Agent
from core.brain.router import Router
from core.brain.snapshots import SnapshotCache
from core.briefing import service as brief_service
from core.briefing.api import router as brief_router
from core.connectors.base import CONNECTORS, SecretSpec
from core.memory.db import Database, get_db
from core.security import secrets as secret_store
from core.security.catalog import CORE_SECRETS
from core.security.redact import redact
from core.tools import builtin
from core.tools.executor import Executor, set_active as set_active_executor

log = logging.getLogger("jarvis.server")

CLIENT_BOUND = ("state", "wake", "assistant.delta", "assistant.done", "ui.layout", "confirm.request",
                "toast", "gesture", "transcript", "settings.changed", "settings", "hud.dismiss", "brief.ready")
CLIENT_SOURCES = {"keyboard", "voice", "phone"}
MAX_TEXT = 8000
MAX_QUEUE = 1000
WS_AUTH_TIMEOUT_S = 5.0
HEALTH_TTL_S = 30.0
SETTING_KEY_RE = re.compile(r"^[a-z0-9_.]{1,64}$")
WAKE_SOURCES = {"voice", "gesture", "hotkey", "open", "phone"}
# The HUD settings sheet predates the senses settings; translate its keys at the boundary.
# HUD "voice_enabled" = speak answers (senses: voice_tts); HUD "wake_word_enabled" = mic + wake word
# (senses: voice_enabled).
HUD_TO_CORE = {"voice_enabled": "voice_tts", "wake_word_enabled": "voice_enabled"}
# Kill switch: modules whose supervisors are stopped on disarm (camera, transport) and restarted on arm.
KILL_SWITCH_MODULES = ("core.senses.gauntlet", "core.link.service")
TAURI_ORIGINS = ["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"]
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def allowed_origins() -> list[str]:
    """Only the Tauri webview (plus the Vite dev server when JARVIS_DEV=1) may call core from a browser."""
    return TAURI_ORIGINS + (DEV_ORIGINS if os.environ.get("JARVIS_DEV") == "1" else [])


class SecretIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=8192)


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    source: str = "keyboard"


class _Client:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=MAX_QUEUE)
        self.overflow = False

    def push(self, msg: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(msg)  # synchronous, so bus ordering is preserved per client
        except asyncio.QueueFull:
            self.overflow = True


class Core:
    """Owns every long-lived component and their bus wiring."""

    def __init__(self, token: str, *, db: Database | None = None, bus: Bus | None = None,
                 http: httpx.AsyncClient | None = None, load_plugins: bool = True) -> None:
        self.token = token
        self.bus = bus or global_bus
        self.db = db or get_db()
        self.router = Router(self.bus, self.db, http=http)
        self.executor = Executor(self.bus, self.db)
        self.snapshots = SnapshotCache(self.db)
        self.agent = Agent(self.bus, self.db, self.router, self.executor, self.snapshots)
        self.scheduler = Scheduler(self.bus, self.snapshots)
        self.load_plugins = load_plugins
        self.report = plugin_mod.PluginReport()
        self.clients: set[_Client] = set()
        self.last_state: str = "idle"
        self.last_layout: dict[str, Any] | None = None
        self._health: tuple[float, list[dict[str, Any]]] | None = None
        self._wired: list[tuple[str, Any]] = []
        self._halted: set[str] = set()

    # ---- bus wiring -----------------------------------------------------
    def _sub(self, type_: str, handler: Any) -> None:
        self.bus.subscribe(type_, handler)
        self._wired.append((type_, handler))

    async def _bridge(self, ev: dict[str, Any]) -> None:
        t = ev["type"]
        if t not in CLIENT_BOUND:
            return
        data = ev.get("data") or {}
        if t == "state":
            self.last_state = str(data.get("value", "idle"))
        elif t == "ui.layout":
            self.last_layout = data
        msg = {"type": t, "data": data}
        for c in list(self.clients):
            c.push(msg)

    # ---- settings -------------------------------------------------------
    def hud_settings(self) -> dict[str, Any]:
        g = self.db.get_setting
        return {"local_model": g("local_model"), "voice_enabled": bool(g("voice_tts", True)),
                "gauntlet_armed": bool(g("gauntlet_armed", False)),
                "wake_word_enabled": bool(g("voice_enabled", True)), "armed": self.executor.is_armed()}

    async def _on_settings_set(self, data: dict[str, Any]) -> None:
        """Bus entry for `settings.set` published by other components (events we emitted are skipped)."""
        if data.get("applied"):
            return
        await self.apply_setting(data.get("key"), data.get("value"))

    async def apply_setting(self, key: Any, value: Any, *, hud: bool = False) -> None:
        if hud and isinstance(key, str):
            key = HUD_TO_CORE.get(key, key)
        if not isinstance(key, str) or not SETTING_KEY_RE.match(key):
            return
        if key == "armed":
            value = value is True
        elif not isinstance(value, (str, int, float, bool)) or (isinstance(value, str) and len(value) > 500):
            return
        if not self.executor.is_armed() and key in ("hands_enabled", "gauntlet_armed") and value:
            await self.bus.publish("toast", {"level": "warn", "text": "JARVIS is disarmed; re-arm it first."})
            return
        self.db.set_setting(key, value)
        await self._announce(key, value)
        if key == "armed":
            await self._kill_switch(bool(value))
        await self.bus.publish("settings", self.hud_settings())

    async def _announce(self, key: str, value: Any) -> None:
        # `settings.set` (applied) lets senses/hands/link update their live overrides immediately.
        await self.bus.publish("settings.set", {"key": key, "value": value, "applied": True})
        await self.bus.publish("settings.changed", {"key": key, "value": value})

    async def _kill_switch(self, armed: bool) -> None:
        """Disarm: hands + gauntlet (camera) + phone link off. Arm: hands and link back; gauntlet stays off."""
        if armed:
            self.db.set_setting("hands_enabled", True)
            await self._announce("hands_enabled", True)
        else:
            for k in ("hands_enabled", "gauntlet_armed"):
                self.db.set_setting(k, False)
                await self._announce(k, False)
        for name in KILL_SWITCH_MODULES:
            mod = self.report.modules.get(name)
            if mod is None:
                continue
            try:
                if not armed and name in self.report.started:
                    await asyncio.wait_for(mod.stop(), 10.0)
                    self._halted.add(name)
                elif armed and name in self._halted:
                    self._halted.discard(name)
                    await asyncio.wait_for(mod.start(), 30.0)
            except Exception as exc:
                log.warning("kill switch: %s failed: %s", name, redact(f"{type(exc).__name__}: {exc}"))
        await self.bus.publish("toast", {"level": "info" if armed else "warn",
                                         "text": "JARVIS armed." if armed else
                                         "JARVIS disarmed: hands, gauntlet and phone link are off."})

    async def on_system_event(self, action: str, payload: dict[str, Any], client: "_Client | None") -> None:
        """Events the HUD sends with panel_id `_system`."""
        if action == "wake":
            src = payload.get("source")
            await self.bus.publish("wake", {"source": src if src in WAKE_SOURCES else "open"})
        elif action == "mode.request":
            mode = payload.get("mode")
            if mode in builtin.MODES:
                # The HUD already shows that mode's skeleton; remember it so a reconnect restores it.
                self.last_layout = builtin.normalize_layout({"mode": mode, "panels": []})
        elif action == "hud.ready" and client is not None:
            client.push({"type": "settings", "data": self.hud_settings()})

    def wire(self) -> None:
        builtin.bind(self.bus, self.db)
        set_active_executor(self.executor)
        self.executor.attach()
        self.agent.attach()
        self._sub("*", self._bridge)
        self._sub("settings.set", self._on_settings_set)

    def unwire(self) -> None:
        self.executor.detach()
        self.agent.detach()
        for t, h in self._wired:
            subs = self.bus._subs.get(t, [])
            if h in subs:
                subs.remove(h)
        self._wired.clear()
        builtin.bind(None, None)
        set_active_executor(None)

    async def startup(self) -> None:
        self.wire()
        if self.load_plugins:
            self.report = plugin_mod.discover()
            await plugin_mod.start_plugins(self.report)
        self.scheduler.start()
        self.brief = brief_service.attach(self.db, self.bus, router=self.router, snapshots=self.snapshots)
        if self.load_plugins:  # production only: tests never start the evening build job or build briefs
            self.brief.start()

    async def shutdown(self) -> None:
        if getattr(self, "brief", None):
            await self.brief.stop()
        await self.scheduler.stop()
        await plugin_mod.stop_plugins(self.report)
        await self.router.aclose()
        self.unwire()

    # ---- setup status ---------------------------------------------------
    def secret_specs(self) -> list[SecretSpec]:
        seen: dict[str, SecretSpec] = {}
        for s in [*CORE_SECRETS, *self.report.extra_secrets(),
                  *(s for c in CONNECTORS.values() for s in c.secrets)]:
            seen.setdefault(s.name, s)
        return list(seen.values())

    async def connector_status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        if self._health and now - self._health[0] < HEALTH_TTL_S:
            return self._health[1]

        async def one(c: Any) -> dict[str, Any]:
            try:
                ok, err = await asyncio.wait_for(c.health(), 5.0)
            except Exception as exc:
                ok, err = False, f"{type(exc).__name__}: {exc}"
            row: dict[str, Any] = {"id": c.id, "name": c.name or c.id, "ok": bool(ok),
                                   "error": redact(err) if err else None}
            if any(s.kind == "sso" for s in c.secrets):
                row["kind"] = "sso"
            elif any(s.kind == "login" for s in c.secrets):
                row["kind"] = "login"
                row["fields"] = getattr(c, "login_fields", None) or [
                    {"name": "username", "label": "Username"},
                    {"name": "password", "label": "Password", "secret": True}]
            return row

        rows = list(await asyncio.gather(*(one(c) for c in CONNECTORS.values())))
        for e in self.report.errors:  # connector modules that failed to load still show up
            if e["module"].startswith("core.connectors."):
                short = e["module"].rsplit(".", 1)[1]
                rows.append({"id": short, "name": short, "ok": False, "error": e["error"]})
        self._health = (now, rows)
        return rows

    @staticmethod
    def _has_secret(name: str) -> bool:
        try:
            return secret_store.has_secret(name)
        except Exception:
            return False


def create_app(token: str, *, db: Database | None = None, bus: Bus | None = None,
               http: httpx.AsyncClient | None = None, load_plugins: bool = True) -> FastAPI:
    core = Core(token, db=db, bus=bus, http=http, load_plugins=load_plugins)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await core.startup()
        mount_plugin_routers()
        try:
            yield
        finally:
            await core.shutdown()

    app = FastAPI(title="JARVIS core", version=VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.core = core
    app.add_middleware(CORSMiddleware, allow_origins=allowed_origins(), allow_methods=["GET", "POST"],
                       allow_headers=["X-Jarvis-Token", "Content-Type"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])

    mounted: set[str] = set()

    def mount_plugin_routers() -> None:
        """Plug-in modules may expose a FastAPI `router`; it is mounted behind the token check."""
        for name, mod in core.report.modules.items():
            r = getattr(mod, "router", None)
            if isinstance(r, APIRouter) and name not in mounted:
                app.include_router(r, dependencies=[Depends(require_token)])
                mounted.add(name)

    def token_ok(candidate: str | None) -> bool:
        return bool(candidate) and pysecrets.compare_digest(candidate.encode(), core.token.encode())

    async def require_token(x_jarvis_token: str | None = Header(default=None)) -> None:
        if not token_ok(x_jarvis_token):
            raise HTTPException(status_code=401, detail="unauthorized")

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_req: Request, _exc: RequestValidationError) -> JSONResponse:
        # never echo the offending input (it may be a secret)
        return JSONResponse({"ok": False, "error": "invalid request"}, status_code=422)

    # ---- REST -----------------------------------------------------------
    app.include_router(brief_router, dependencies=[Depends(require_token)])

    @app.get("/health", dependencies=[Depends(require_token)])
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": VERSION}

    @app.get("/setup/status", dependencies=[Depends(require_token)])
    async def setup_status() -> dict[str, Any]:
        return {
            "secrets": [{"name": s.name, "label": s.label, "help_url": s.help_url,
                         "set": core._has_secret(s.name), "required": s.required, "kind": s.kind}
                        for s in core.secret_specs()],
            "connectors": await core.connector_status(),
            "plugins": {"loaded": core.report.loaded, "errors": core.report.errors},
            "brain": {"local_model": core.db.get_setting("local_model"),
                      "cloud": core.router.cloud_available(), "armed": core.executor.is_armed()},
        }

    @app.get("/settings", dependencies=[Depends(require_token)])
    async def get_settings() -> dict[str, Any]:
        return core.hud_settings()

    @app.post("/settings", dependencies=[Depends(require_token)])
    async def post_settings(body: dict[str, Any]) -> dict[str, Any]:
        """Token-authenticated settings write (same semantics as ws `settings.set`). The Rust shell uses it
        for the kill switch so disarming never depends on the HUD websocket being alive."""
        for k, v in list(body.items())[:16]:
            await core.apply_setting(k, v, hud=True)
        return core.hud_settings()

    @app.post("/setup/secret", dependencies=[Depends(require_token)])
    async def setup_secret(body: SecretIn) -> dict[str, Any]:
        if body.name not in {s.name for s in core.secret_specs() if s.kind != "sso"}:
            raise HTTPException(status_code=400, detail="unknown secret name")  # sso secrets go through /setup/login
        try:
            secret_store.set_secret(body.name, body.value.strip())
        except Exception as exc:
            log.warning("keyring write failed: %s", type(exc).__name__)
            raise HTTPException(status_code=500, detail="could not store secret") from exc
        core._health = None
        return {"ok": True}

    @app.post("/setup/login/{connector_id}", dependencies=[Depends(require_token)])
    async def setup_login(connector_id: str, fields: dict[str, Any]) -> JSONResponse:
        conn = CONNECTORS.get(connector_id)
        if conn is None:
            raise HTTPException(status_code=404, detail="unknown connector")
        if not any(s.kind in ("login", "sso") for s in conn.secrets):
            raise HTTPException(status_code=400, detail="connector does not use login")
        extra: dict[str, Any] = {}
        try:
            res = await conn.login(**{str(k): v for k, v in fields.items()})
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            for v in fields.values():  # scrub submitted values (passwords) from the message
                if isinstance(v, str) and len(v) >= 3:
                    msg = msg.replace(v, "***")
            return JSONResponse({"ok": False, "error": redact(msg)[:300]}, status_code=400)
        if isinstance(res, dict):
            extra = {k: v for k, v in res.items() if k == "open_window"}
        core._health = None
        return JSONResponse({"ok": True, **extra})

    @app.post("/chat", dependencies=[Depends(require_token)])
    async def chat(body: ChatIn) -> dict[str, Any]:
        source = body.source if body.source in CLIENT_SOURCES else "keyboard"
        await core.bus.publish("user.say", {"text": body.text, "source": source})
        return {"ok": True}

    # ---- WebSocket ------------------------------------------------------
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), WS_AUTH_TIMEOUT_S)
        except Exception:
            await _close(ws)
            return
        cand = first.get("token") if isinstance(first, dict) and first.get("type") == "auth" else None
        if not isinstance(cand, str) or not token_ok(cand):
            await _close(ws)
            return

        client = _Client()
        core.clients.add(client)
        client.push({"type": "state", "data": {"value": core.last_state}})
        if core.last_layout:
            client.push({"type": "ui.layout", "data": core.last_layout})
        core.scheduler.touch()

        async def writer() -> None:
            while True:
                msg = await client.queue.get()
                await ws.send_json(msg)
                if client.overflow:
                    await _close(ws)
                    return

        wtask = asyncio.create_task(writer())
        try:
            while True:
                raw = await ws.receive_text()
                if wtask.done():
                    break
                await _handle_client_message(raw, client)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.debug("ws loop ended", exc_info=True)
        finally:
            core.clients.discard(client)
            wtask.cancel()

    async def _handle_client_message(raw: str, client: _Client) -> None:
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        t, d = msg.get("type"), msg.get("data")
        d = d if isinstance(d, dict) else {}
        if t == "user.say":
            text = d.get("text")
            if isinstance(text, str) and text.strip():
                src = d.get("source") if d.get("source") in CLIENT_SOURCES else "keyboard"
                await core.bus.publish("user.say", {"text": text.strip()[:MAX_TEXT], "source": src})
        elif t == "confirm.response":
            await core.bus.publish("confirm.response", {"id": str(d.get("id", "")),
                                                        "approved": d.get("approved") is True})
        elif t == "ui.event":
            panel_id, action = str(d.get("panel_id", ""))[:64], str(d.get("action", ""))[:64]
            payload = d.get("payload") if isinstance(d.get("payload"), dict) else {}
            if panel_id == "_system":
                await core.on_system_event(action, payload, client)
            else:
                await core.bus.publish("ui.event", {"panel_id": panel_id, "action": action, "payload": payload})
        elif t == "settings.set":
            await core.apply_setting(d.get("key"), d.get("value"), hud=True)

    async def _close(ws: WebSocket) -> None:
        try:
            await ws.close(code=1008)
        except Exception:
            pass

    return app
