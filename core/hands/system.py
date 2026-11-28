"""Screenshot, clipboard, system status, power."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from core.tools.registry import Tier, tool
from ._common import TAGS, err, win_call
from .paths import user_home

MAX_CLIP = 4000


def _shot() -> dict:
    from PIL import ImageGrab  # type: ignore
    d = user_home() / "Pictures" / "JARVIS"
    d.mkdir(parents=True, exist_ok=True)
    p = d / time.strftime("screenshot-%Y%m%d-%H%M%S.png")
    ImageGrab.grab(all_screens=True).save(p)
    return {"path": str(p)}


def _clip_get() -> dict:
    import win32clipboard as wc  # type: ignore
    for _ in range(5):
        try:
            wc.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    else:
        return {"ok": False, "error": "clipboard busy"}
    try:
        text = wc.GetClipboardData(wc.CF_UNICODETEXT) if wc.IsClipboardFormatAvailable(wc.CF_UNICODETEXT) else ""
    finally:
        wc.CloseClipboard()
    return {"text": text[:MAX_CLIP], "truncated": len(text) > MAX_CLIP, "untrusted": True}


def _clip_set(text: str) -> dict:
    import win32clipboard as wc  # type: ignore
    wc.OpenClipboard()
    try:
        wc.EmptyClipboard()
        wc.SetClipboardData(wc.CF_UNICODETEXT, text)
    finally:
        wc.CloseClipboard()
    return {"chars": len(text)}


def _status() -> dict:
    import psutil  # type: ignore
    out: dict[str, Any] = {"cpu_percent": psutil.cpu_percent(interval=0.3),
                           "ram_percent": psutil.virtual_memory().percent}
    b = psutil.sensors_battery()
    out["battery"] = None if b is None else {"percent": round(b.percent), "plugged": bool(b.power_plugged)}
    try:  # fixed argv, no shell
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                           creationflags=0x08000000)
        u, mu, mt, tmp = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        out["gpu"] = {"util_percent": int(u), "vram_used_mb": int(mu), "vram_total_mb": int(mt), "temp_c": int(tmp)}
    except Exception:
        out["gpu"] = None
    return out


def _power(kind: str) -> dict:
    if kind == "sleep":
        import ctypes
        ctypes.windll.powrprof.SetSuspendState(False, False, False)  # type: ignore[attr-defined]
    else:
        flag = "/s" if kind == "shutdown" else "/r"
        subprocess.run(["shutdown", flag, "/t", "30", "/c", "JARVIS: requested by user"], check=True,
                       creationflags=0x08000000)
    return {"action": kind, "note": "30 s delay; run `shutdown /a` to abort" if kind != "sleep" else ""}


@tool(name="screenshot", tier=Tier.SAFE, description="Take a screenshot; saved to Pictures/JARVIS. Returns the path.", tags=TAGS)
async def screenshot(**args: Any) -> dict:
    return await win_call(_shot)


@tool(name="clipboard_get", tier=Tier.SAFE, private=True, description="Read the clipboard text (untrusted content).", tags=TAGS)
async def clipboard_get(**args: Any) -> dict:
    return await win_call(_clip_get)


@tool(name="system_status", tier=Tier.SAFE, description="CPU, RAM, GPU and battery status.", tags=TAGS)
async def system_status(**args: Any) -> dict:
    return await win_call(_status)


@tool(name="clipboard_set", tier=Tier.CONFIRM, description="Replace the clipboard text.",
      schema={"type": "object", "properties": {"text": {"type": "string", "maxLength": 20000}}, "required": ["text"]},
      summary=lambda a: f"Set clipboard to: {str(a.get('text'))[:80]!r}", tags=TAGS + ["deny-untrusted"])
async def clipboard_set(**args: Any) -> dict:
    t = args.get("text")
    if not isinstance(t, str) or len(t) > 20000:
        return err("text (<=20000 chars) required")
    return await win_call(_clip_set, t)


def _mk_power(kind: str, label: str):
    @tool(name=kind, tier=Tier.CONFIRM, description=f"{label} the PC (30 s delay for shutdown/restart).",
          summary=lambda a, _l=label: f"{_l} the computer", tags=TAGS)
    async def _fn(**args: Any) -> dict:
        return await win_call(_power, kind)
    _fn.__name__ = kind
    return _fn


shutdown = _mk_power("shutdown", "Shut down")
restart = _mk_power("restart", "Restart")
sleep = _mk_power("sleep", "Put to sleep")
