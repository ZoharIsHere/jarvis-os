"""Shared helpers for senses + hands: data dir, settings accessor, idle time.

Everything here is import-safe on any platform (no heavy/Windows imports at module level).
"""
from __future__ import annotations

import asyncio
import inspect
import os
import sys
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"

# Defaults used when core.memory.settings is not available (or has no value).
DEFAULTS: dict[str, Any] = {
    "voice_enabled": True,
    "voice_tts": True,
    "voice_language": None,        # None = auto-detect (English + Hebrew)
    "whisper_model": "small",
    "piper_voice": "en_GB-alan-medium",
    "wake_threshold": 0.45,
    "wake_model_path": "",         # optional custom "jarvis" onnx model
    "voice_barge_in": True,
    "gauntlet_armed": False,
    "focus_mode": False,
    "hands_enabled": True,
}

_overrides: dict[str, Any] = {}


def data_dir() -> Path:
    """%APPDATA%/jarvis-os on Windows; XDG-ish elsewhere. JARVIS_DATA_DIR overrides."""
    env = os.environ.get("JARVIS_DATA_DIR")
    if env:
        p = Path(env)
    elif IS_WINDOWS:
        p = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "jarvis-os"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "jarvis-os"
    p.mkdir(parents=True, exist_ok=True)
    return p


def set_override(key: str, value: Any) -> None:
    """Live override (fed from `settings.set` bus events); wins over the store."""
    _overrides[key] = value


def clear_overrides() -> None:
    _overrides.clear()


async def setting(key: str, default: Any = None) -> Any:
    """Read a setting. Order: live override -> core.memory.settings.get_setting -> DEFAULTS."""
    if key in _overrides:
        return _overrides[key]
    fallback = DEFAULTS.get(key, default) if default is None else default
    try:
        from core.memory.settings import get_setting  # type: ignore
    except Exception:
        return fallback
    try:
        try:
            val = get_setting(key, fallback)
        except TypeError:
            val = get_setting(key)
        if inspect.isawaitable(val):
            val = await val
    except Exception:
        return fallback
    return fallback if val is None else val


def idle_seconds() -> float:
    """Seconds since last keyboard/mouse input (Windows GetLastInputInfo). 0.0 elsewhere."""
    if not IS_WINDOWS:
        return 0.0
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):  # type: ignore[attr-defined]
            return 0.0
        tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF  # type: ignore[attr-defined]
        return max(0.0, ((tick - info.dwTime) & 0xFFFFFFFF) / 1000.0)
    except Exception:
        return 0.0


def download(url: str, dest: Path, timeout: float = 60.0) -> Path:
    """Blocking download to dest (atomic via .part). Only https."""
    if not url.startswith("https://"):
        raise ValueError("only https downloads allowed")
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:  # noqa: S310
        while chunk := r.read(1 << 16):
            f.write(chunk)
    tmp.replace(dest)
    return dest


async def publish(type_: str, data: dict | None = None, bus: Any = None) -> None:
    if bus is None:
        from core.app.bus import bus as _bus
        bus = _bus
    await bus.publish(type_, data or {})


def run_threadsafe(loop: asyncio.AbstractEventLoop, coro) -> None:
    asyncio.run_coroutine_threadsafe(coro, loop)


_listening = False


def listen_for_settings(bus: Any = None) -> None:
    """Mirror `settings.set` bus events into live overrides (idempotent)."""
    global _listening
    if _listening:
        return
    if bus is None:
        from core.app.bus import bus as _bus
        bus = _bus

    async def _h(data: dict) -> None:
        if "key" in data:
            set_override(str(data["key"]), data.get("value"))

    bus.subscribe("settings.set", _h)
    _listening = True
