"""Window management tools."""
from __future__ import annotations

from typing import Any

from core.tools.registry import Tier, tool
from . import _win
from ._common import TAGS, err, win_call

_T = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}


def _find(title: str) -> list[dict]:
    t = title.lower()
    return [w for w in _win.enum_windows() if t in w["title"].lower()]


def _window_list() -> dict:
    ws = _win.enum_windows()[:60]
    return {"windows": [w["title"] for w in ws], "untrusted": True}


def _active() -> dict:
    f = _win.foreground()
    return {"title": f["title"], "process": f["process"], "pid": f["pid"], "untrusted": True}


def _focus(title: str) -> dict:
    import win32con, win32gui  # type: ignore
    ms = _find(title)
    if not ms:
        return {"ok": False, "error": "no matching window"}
    hwnd = ms[0]["hwnd"]
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    _win.key_combo([0x12])  # tap Alt: lets SetForegroundWindow succeed
    win32gui.SetForegroundWindow(hwnd)
    return {"focused": ms[0]["title"]}


def _minimize_all() -> dict:
    import win32com.client  # type: ignore
    win32com.client.Dispatch("Shell.Application").MinimizeAll()
    return {}


def _lock() -> dict:
    import ctypes
    ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
    return {}


def _close(title: str) -> dict:
    import win32con, win32gui  # type: ignore
    ms = _find(title)
    if not ms:
        return {"ok": False, "error": "no matching window"}
    if len(ms) > 1:
        return {"ok": False, "error": "ambiguous title", "matches": [m["title"] for m in ms[:8]]}
    win32gui.PostMessage(ms[0]["hwnd"], win32con.WM_CLOSE, 0, 0)   # polite close, app may prompt to save
    return {"closed": ms[0]["title"]}


@tool(name="window_list", tier=Tier.SAFE, description="List visible window titles.", tags=TAGS)
async def window_list(**args: Any) -> dict:
    return await win_call(_window_list)


@tool(name="get_active_window", tier=Tier.SAFE, description="Title and process of the focused window.", tags=TAGS)
async def get_active_window(**args: Any) -> dict:
    return await win_call(_active)


@tool(name="window_focus", tier=Tier.SAFE, description="Bring the first window whose title contains the text to front.",
      schema=_T, tags=TAGS)
async def window_focus(**args: Any) -> dict:
    t = args.get("title")
    if not isinstance(t, str) or not t.strip():
        return err("title required")
    return await win_call(_focus, t.strip())


@tool(name="window_minimize_all", tier=Tier.SAFE, description="Minimize all windows (show desktop).", tags=TAGS)
async def window_minimize_all(**args: Any) -> dict:
    return await win_call(_minimize_all)


@tool(name="lock_screen", tier=Tier.SAFE, description="Lock the Windows session.", tags=TAGS)
async def lock_screen(**args: Any) -> dict:
    return await win_call(_lock)


@tool(name="task_view", tier=Tier.SAFE, description="Open Windows Task View (Win+Tab).", tags=TAGS)
async def task_view(**args: Any) -> dict:
    return await win_call(lambda: _win.key_combo([0x5B, 0x09]) or {})


@tool(name="desktop_switch", tier=Tier.SAFE, description="Switch virtual desktop left or right.",
      schema={"type": "object", "properties": {"direction": {"enum": ["left", "right"]}}, "required": ["direction"]},
      tags=TAGS)
async def desktop_switch(**args: Any) -> dict:
    d = args.get("direction")
    if d not in ("left", "right"):
        return err("direction must be left or right")
    vk = 0x25 if d == "left" else 0x27
    return await win_call(lambda: _win.key_combo([0x11, 0x5B, vk]) or {})


@tool(name="close_window", tier=Tier.CONFIRM, description="Politely close the window matching a title.",
      schema=_T, summary=lambda a: f"Close window matching '{a.get('title')}'", tags=TAGS)
async def close_window(**args: Any) -> dict:
    t = args.get("title")
    if not isinstance(t, str) or not t.strip():
        return err("title required")
    return await win_call(_close, t.strip())
