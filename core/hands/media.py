"""Media + volume tools (SAFE)."""
from __future__ import annotations

from typing import Any

from core.tools.registry import Tier, tool
from . import _win
from ._common import TAGS, err, gate, win_call


def _media_key(vk: int) -> dict:
    _win.key_combo([vk])
    return {}


@tool(name="media_play_pause", tier=Tier.SAFE, description="Toggle play/pause of the current media.", tags=TAGS)
async def media_play_pause(**args: Any) -> dict:
    return await win_call(_media_key, 0xB3)


@tool(name="media_next", tier=Tier.SAFE, description="Skip to the next track.", tags=TAGS)
async def media_next(**args: Any) -> dict:
    return await win_call(_media_key, 0xB0)


@tool(name="media_prev", tier=Tier.SAFE, description="Go to the previous track.", tags=TAGS)
async def media_prev(**args: Any) -> dict:
    return await win_call(_media_key, 0xB1)


def _seek(seconds: int) -> dict:
    # Left/Right arrows seek 5 s in most players/browsers. Only these two keys, nothing else.
    n = max(1, min(12, round(abs(seconds) / 5)))
    vk = 0x27 if seconds > 0 else 0x25
    for _ in range(n):
        _win.key_combo([vk])
    return {"seconds": seconds}


@tool(name="media_seek", tier=Tier.SAFE, description="Seek forward/backward in the focused player (arrow keys, ~5 s each).",
      schema={"type": "object", "properties": {"seconds": {"type": "integer", "minimum": -60, "maximum": 60}},
              "required": ["seconds"]}, tags=TAGS)
async def media_seek(**args: Any) -> dict:
    try:
        s = int(args.get("seconds", 0))
    except (TypeError, ValueError):
        return err("seconds must be an integer")
    if not -60 <= s <= 60 or s == 0:
        return err("seconds must be in [-60,60] and non-zero")
    return await win_call(_seek, s)


def _endpoint():
    from comtypes import CLSCTX_ALL, CoInitialize  # type: ignore
    from ctypes import POINTER, cast
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume  # type: ignore

    try:
        CoInitialize()
    except Exception:
        pass
    dev = AudioUtilities.GetSpeakers()
    vol = getattr(dev, "EndpointVolume", None)   # pycaw >= 2024
    if vol is None:
        iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        vol = cast(iface, POINTER(IAudioEndpointVolume))
    return vol


def _volume_set(level: int) -> dict:
    _endpoint().SetMasterVolumeLevelScalar(level / 100.0, None)
    return {"volume": level}


def _volume_adjust(delta: int) -> dict:
    ep = _endpoint()
    cur = ep.GetMasterVolumeLevelScalar() * 100.0
    new = int(max(0, min(100, round(cur + delta))))
    ep.SetMasterVolumeLevelScalar(new / 100.0, None)
    return {"volume": new}


@tool(name="volume_set", tier=Tier.SAFE, description="Set master volume 0-100.",
      schema={"type": "object", "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
              "required": ["level"]}, tags=TAGS)
async def volume_set(**args: Any) -> dict:
    try:
        lvl = int(args["level"])
    except (KeyError, TypeError, ValueError):
        return err("level (0-100) required")
    if not 0 <= lvl <= 100:
        return err("level must be 0-100")
    return await win_call(_volume_set, lvl)


@tool(name="volume_adjust", tier=Tier.SAFE, description="Change master volume by a relative amount (-100..100).",
      schema={"type": "object", "properties": {"delta": {"type": "integer", "minimum": -100, "maximum": 100}},
              "required": ["delta"]}, tags=TAGS)
async def volume_adjust(**args: Any) -> dict:
    try:
        d = int(args["delta"])
    except (KeyError, TypeError, ValueError):
        return err("delta required")
    if not -100 <= d <= 100:
        return err("delta must be -100..100")
    return await win_call(_volume_adjust, d)


@tool(name="volume_mute", tier=Tier.SAFE, description="Toggle mute.", tags=TAGS)
async def volume_mute(**args: Any) -> dict:
    return await win_call(_media_key, 0xAD)
