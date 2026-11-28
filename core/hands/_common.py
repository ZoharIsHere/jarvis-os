"""Shared plumbing for hands tools."""
from __future__ import annotations

import asyncio
from typing import Any, Callable

from core.senses._util import IS_WINDOWS, setting

TAGS = ["hands"]


def unsupported() -> dict[str, Any]:
    return {"ok": False, "error": "unsupported platform"}


def err(msg: str) -> dict[str, Any]:
    return {"ok": False, "error": msg}


async def win_call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Run a blocking Windows implementation in a thread with uniform error handling.

    Checks the kill switch (`hands_enabled`) and the platform first.
    """
    if not await setting("hands_enabled", True):
        return err("hands are disarmed")
    if not IS_WINDOWS:
        return unsupported()
    try:
        res = await asyncio.to_thread(fn, *args, **kwargs)
    except Exception as e:  # tools never raise into the agent loop
        return err(f"{type(e).__name__}: {e}")
    if isinstance(res, dict):
        res.setdefault("ok", True)
        return res
    return {"ok": True, "result": res}


async def gate() -> dict[str, Any] | None:
    """Return an error dict if hands cannot run on this host, else None (for validate-first tools)."""
    if not await setting("hands_enabled", True):
        return err("hands are disarmed")
    if not IS_WINDOWS:
        return unsupported()
    return None
