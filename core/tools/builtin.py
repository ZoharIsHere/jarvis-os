"""Built-in tools: show_panels, remember, recall, get_time, set_setting."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from core.app.bus import Bus, bus as _global_bus
from core.memory.db import Database, get_db
from core.tools.context import TURN_PRIVATE
from core.tools.registry import REGISTRY, Tier, tool

_bus: Bus | None = None
_db: Database | None = None


def bind(bus: Bus | None, db: Database | None) -> None:
    """Point built-in tools at a specific bus/db (app bootstrap and tests)."""
    global _bus, _db
    _bus, _db = bus, db


def _the_bus() -> Bus:
    return _bus or _global_bus


def _the_db() -> Database:
    return _db or get_db()


MODES = {"chat", "focus", "planner", "health", "study", "control", "briefing", "custom"}
ACCENTS = {"cyan", "amber", "red"}
PANEL_TYPES = {"text", "list", "timeline", "metric", "gauge", "chart", "table", "checklist",
               "code", "confirm", "gesture", "media"}
MAX_PANELS = 12
# Only the user (HUD / tray) may flip these; the assistant can never change them even with approval.
PROTECTED_SETTINGS = {"armed", "hands_enabled", "gauntlet_armed", "voice_enabled", "url_allowlist",
                      "rate_limit_per_min", "ollama_url"}
SETTING_KEY_RE = re.compile(r"^[a-z0-9_.]{1,64}$")
MODEL_RE = re.compile(r"^[a-z0-9.\-]+$")
CLOUD_MODELS = {"gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-2.0-flash"}
GROQ_MODELS = {"llama-3.3-70b-versatile", "llama-3.1-8b-instant"}
LOCAL_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,63}$")


def _v_cloud(v: Any) -> bool:
    return isinstance(v, str) and bool(MODEL_RE.match(v)) and v in CLOUD_MODELS


def _v_groq(v: Any) -> bool:
    return isinstance(v, str) and bool(MODEL_RE.match(v)) and v in GROQ_MODELS


# key -> validator. Anything not listed here cannot be set by the assistant.
SETTABLE: dict[str, Any] = {
    "local_model": lambda v: isinstance(v, str) and bool(LOCAL_MODEL_RE.match(v)),
    "cloud_model": _v_cloud,
    "groq_model": _v_groq,
    "router_mode": lambda v: v in ("auto", "local", "cloud"),
    "voice_tts": lambda v: isinstance(v, bool),
}


def normalize_layout(raw: dict[str, Any]) -> dict[str, Any]:
    mode = raw.get("mode") if raw.get("mode") in MODES else "custom"
    accent = raw.get("accent") if raw.get("accent") in ACCENTS else "cyan"
    panels: list[dict[str, Any]] = []
    for i, p in enumerate((raw.get("panels") or [])[:MAX_PANELS]):
        if not isinstance(p, dict):
            continue
        ptype = p.get("type") if p.get("type") in PANEL_TYPES else "text"
        span = p.get("span") if p.get("span") in (1, 2, 3) else 1
        data = p.get("data") if isinstance(p.get("data"), dict) else {}
        actions = [{"id": str(a.get("id", ""))[:64], "label": str(a.get("label", ""))[:64]}
                   for a in (p.get("actions") or []) if isinstance(a, dict) and a.get("id")][:6]
        panel = {"id": str(p.get("id") or f"p{i + 1}")[:64], "type": ptype,
                 "title": str(p.get("title", ""))[:120], "span": span,
                 "data": data, "actions": actions}
        if p.get("rows") in (1, 2, 3, 4):
            panel["rows"] = p["rows"]
        panels.append(panel)
    return {"mode": mode, "accent": accent, "panels": panels}


SHOW_PANELS_DESCRIPTION = (
    "Choose the HUD layout that fits the task. Args: mode (chat|focus|planner|health|study|control|"
    "briefing|custom), accent (cyan|amber|red), panels: list of {id, type, title, span 1-3, rows? 1-4, data, "
    "actions? [{id,label}]}. Panels sit on a 3-column grid. Send only {mode} to get that mode's empty skeleton. "
    "Panel data by type (all accept data.empty as empty-state text): "
    "text {markdown} (no HTML, no links); "
    "list {ordered?, items:[string | {label, detail?, value?, tag?, state?: ok|warn|alert}]}; "
    "timeline {start:'07:00', end:'22:00', now?:'HH:MM', events:[{start:'HH:MM', end:'HH:MM', title, "
    "location?, kind?: ''|focus|warn|alert}]}; "
    "metric {value, unit?, label?, delta?, trend?: up|down|flat, sub?, state?}; "
    "gauge {value, min?=0, max?=100, unit?, label?, target?, state?}; "
    "chart {series:[{name?, points:[numbers]}], x_labels?, min?, max?, target?}; "
    "table {columns:[label | {key,label,align?}], rows:[[cells] | {key:value}]} (grades are 0-100); "
    "checklist {items:[{id, label, done, due?, late?}]}; "
    "code {code, language?, filename?}; gesture {armed?, mappings?:[{gesture,label}]}; "
    "media {kind?, src?, caption?} (src must be a data: or blob: URL). Unknown types render as text."
)


@tool(name="show_panels", tier=Tier.SAFE, private=False, description=SHOW_PANELS_DESCRIPTION,
      schema={"type": "object",
              "properties": {"mode": {"type": "string"}, "accent": {"type": "string"},
                             "panels": {"type": "array"}},
              "required": ["mode"]})
async def show_panels(**args: Any) -> dict[str, Any]:
    layout = normalize_layout(args)
    await _the_bus().publish("ui.layout", layout)
    return {"ok": True, "mode": layout["mode"], "panels": len(layout["panels"])}


@tool(name="remember", tier=Tier.SAFE, private=False,
      tags=["memory-write"],
      description="Store a durable fact or preference about the user for later recall.",
      schema={"type": "object", "properties": {"text": {"type": "string", "maxLength": 2000},
                                               "tags": {"type": "string", "maxLength": 200}},
              "required": ["text"]})
async def remember(text: str, tags: str = "") -> dict[str, Any]:
    private = TURN_PRIVATE.get()
    mid = _the_db().add_memory(text.strip()[:2000], tags.strip()[:200], private=private)
    return {"ok": True, "id": mid, "private": private} if private else {"ok": True, "id": mid}


@tool(name="recall", tier=Tier.SAFE, private=False,
      description="Search stored memories by keywords.",
      schema={"type": "object", "properties": {"query": {"type": "string"},
                                               "limit": {"type": "integer", "minimum": 1, "maximum": 20}},
              "required": ["query"]})
async def recall(query: str, limit: int = 8) -> dict[str, Any]:
    in_private = TURN_PRIVATE.get()
    rows = _the_db().search_memories(query, limit=limit, include_private=in_private)
    out: dict[str, Any] = {"ok": True,
                           "memories": [{"id": r["id"], "text": r["text"], "tags": r["tags"]} for r in rows]}
    if any(r.get("private") for r in rows):
        out["private"] = True  # the agent keeps the turn private (local-only) from here on
    return out


@tool(name="get_time", tier=Tier.SAFE, private=False,
      description="Current local date, time and weekday.", schema={"type": "object", "properties": {}})
async def get_time() -> dict[str, Any]:
    now = datetime.now().astimezone()
    return {"ok": True, "iso": now.isoformat(timespec="seconds"), "weekday": now.strftime("%A"),
            "tz": now.tzname()}


def _set_setting_summary(args: dict[str, Any]) -> str:
    return f"Change setting '{args.get('key')}' to {args.get('value')!r}"


@tool(name="set_setting", tier=Tier.CONFIRM, private=False, summary=_set_setting_summary,
      description="Change a JARVIS setting (e.g. local_model, router_mode). Requires user confirmation.",
      schema={"type": "object",
              "properties": {"key": {"type": "string"},
                             "value": {"type": ["string", "number", "boolean"]}},
              "required": ["key", "value"]})
async def set_setting(key: str, value: Any) -> dict[str, Any]:
    if not isinstance(key, str) or not SETTING_KEY_RE.match(key) or key in PROTECTED_SETTINGS \
            or key not in SETTABLE:
        return {"ok": False, "error": f"setting '{key}' cannot be changed by the assistant"}
    if not SETTABLE[key](value):
        return {"ok": False, "error": f"invalid value for setting '{key}'"}
    _the_db().set_setting(key, value)
    await _the_bus().publish("settings.set", {"key": key, "value": value, "applied": True})
    await _the_bus().publish("settings.changed", {"key": key, "value": value})
    return {"ok": True, "key": key}


BUILTIN_NAMES = {"show_panels", "remember", "recall", "get_time", "set_setting"}
assert BUILTIN_NAMES <= set(REGISTRY)
