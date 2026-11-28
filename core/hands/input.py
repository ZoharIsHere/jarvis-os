"""Keyboard injection tools (CONFIRM). Guards against turning these into a shell."""
from __future__ import annotations

from typing import Any

from core.tools.registry import Tier, tool
from . import _win
from ._common import TAGS, err, gate, win_call

MAX_TYPE = 2000
BLOCKED_COMBOS = {frozenset(c) for c in (
    ("win", "r"), ("win", "x"), ("win", "s"), ("ctrl", "alt", "delete"), ("ctrl", "alt", "del"),
    ("win", "l", "ctrl"), ("ctrl", "esc"), ("ctrl", "shift", "esc"),
)}
BARE_BLOCKED = {frozenset({"win"})}  # the Start menu opens on a lone Win press (type-ahead -> shell)
SHELL_PROCESSES = {"cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe", "conhost.exe",
                   "bash.exe", "wsl.exe", "mintty.exe", "regedit.exe", "mmc.exe", "openconsole.exe",
                   "startmenuexperiencehost.exe", "searchhost.exe", "searchapp.exe"}
SHELL_TITLE_WORDS = ("terminal", "powershell", "cmd", "bash", "command prompt")
RUN_DIALOG_TITLES = ("run", "ausführen", "הפעלה")
_ALIASES = {"windows": "win", "cmd": "win", "control": "ctrl", "escape": "esc", "return": "enter", "del": "delete"}


def parse_hotkey(keys: Any) -> list[str]:
    """Validate and normalise a hotkey list. Raises ValueError."""
    if isinstance(keys, str):
        keys = [k for k in keys.replace("+", " ").split() if k]
    if not isinstance(keys, list) or not 1 <= len(keys) <= 5 or not all(isinstance(k, str) for k in keys):
        raise ValueError("keys must be a list of 1-5 key names")
    norm = [_ALIASES.get(k.strip().lower(), k.strip().lower()) for k in keys]
    for k in norm:
        if k not in _win.VK:
            raise ValueError(f"unknown key '{k}'")
    s = frozenset(norm)
    if s in BARE_BLOCKED:
        raise ValueError("this key combination is blocked")
    for blocked in BLOCKED_COMBOS:
        if blocked <= s:
            raise ValueError("this key combination is blocked")
    return norm


def _target_is_shell() -> str | None:
    f = _win.foreground()
    proc, title = f["process"].lower(), f["title"].strip().lower()
    if proc in SHELL_PROCESSES or title in RUN_DIALOG_TITLES:
        return f["process"] or f["title"]
    if proc == "code.exe" and any(w in title for w in SHELL_TITLE_WORDS):  # VS Code integrated terminal
        return f["process"] or f["title"]
    if any(w in title for w in SHELL_TITLE_WORDS):
        return f["process"] or f["title"]
    return None


def _type(text: str) -> dict:
    bad = _target_is_shell()
    if bad:
        return {"ok": False, "error": f"refused: focused window is a shell/run dialog ({bad})"}
    _win.type_unicode(text)
    return {"chars": len(text)}


def _hotkey(keys: list[str]) -> dict:
    _win.key_combo([_win.VK[k] for k in keys])
    return {"keys": keys}


@tool(name="type_text", tier=Tier.CONFIRM, description="Type text into the focused window (refuses terminals/Run dialog).",
      schema={"type": "object", "properties": {"text": {"type": "string", "maxLength": MAX_TYPE}}, "required": ["text"]},
      # the executor refuses (not just confirms) this tool when the turn has touched untrusted content
      summary=lambda a: f"Type {len(str(a.get('text','')))} chars into the focused window: {str(a.get('text'))[:60]!r}",
      tags=TAGS + ["deny-untrusted"])
async def type_text(**args: Any) -> dict:
    t = args.get("text")
    if not isinstance(t, str) or not t or len(t) > MAX_TYPE:
        return err(f"text (1-{MAX_TYPE} chars) required")
    return await win_call(_type, t)


@tool(name="press_hotkey", tier=Tier.CONFIRM, description="Press a key combination, e.g. ['ctrl','shift','t'].",
      schema={"type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}, "maxItems": 5}},
              "required": ["keys"]},
      summary=lambda a: f"Press hotkey {'+'.join(map(str, a.get('keys') or []))}", tags=TAGS + ["deny-untrusted"])
async def press_hotkey(**args: Any) -> dict:
    try:
        keys = parse_hotkey(args.get("keys"))
    except ValueError as e:
        return err(str(e))
    g = await gate()
    if g:
        return g
    return await win_call(_hotkey, keys)
