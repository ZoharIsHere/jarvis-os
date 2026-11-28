"""File tools (CONFIRM), restricted to the user's profile via paths.validate_user_path."""
from __future__ import annotations

import os
import shutil
from typing import Any

from core.tools.registry import Tier, tool
from ._common import TAGS, err, gate, win_call
from .paths import PathError, is_executable_target, is_persistence_location, user_home, validate_user_path


def _move(src: str, dst: str) -> dict:
    shutil.move(src, dst)
    return {"moved_to": dst}


def _trash(p: str) -> dict:
    from send2trash import send2trash  # type: ignore
    send2trash(p)
    return {"trashed": p}


def _open_path(p: str) -> dict:
    os.startfile(p)  # type: ignore[attr-defined]  # noqa: S606 - validated, non-executable
    return {"opened": p}


@tool(name="file_move", tier=Tier.CONFIRM, description="Move/rename a file or folder inside the user profile (never overwrites).",
      schema={"type": "object", "properties": {"src": {"type": "string"}, "dst": {"type": "string"}}, "required": ["src", "dst"]},
      summary=lambda a: f"Move {a.get('src')} -> {a.get('dst')}", tags=TAGS)
async def file_move(**args: Any) -> dict:
    try:
        s = validate_user_path(args.get("src"), must_exist=True)
        d = validate_user_path(args.get("dst"))
    except PathError as e:
        return err(str(e))
    if is_executable_target(d):
        return err("refusing to move into an executable/script file type")
    if is_persistence_location(d, user_home().resolve()):
        return err("destination is a startup/AppData/Start Menu location")
    if d.exists():
        return err("destination already exists")
    if not d.parent.exists():
        return err("destination folder does not exist")
    g = await gate()
    return g or await win_call(_move, str(s), str(d))


@tool(name="file_delete", tier=Tier.CONFIRM, description="Send a file or folder to the Recycle Bin (never permanent).",
      schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
      summary=lambda a: f"Send to Recycle Bin: {a.get('path')}", tags=TAGS)
async def file_delete(**args: Any) -> dict:
    try:
        p = validate_user_path(args.get("path"), must_exist=True)
    except PathError as e:
        return err(str(e))
    g = await gate()
    return g or await win_call(_trash, str(p))


@tool(name="open_path", tier=Tier.CONFIRM, description="Open a folder or document under the user profile (not programs/scripts).",
      schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
      summary=lambda a: f"Open {a.get('path')}", tags=TAGS)
async def open_path(**args: Any) -> dict:
    try:
        p = validate_user_path(args.get("path"), must_exist=True)
    except PathError as e:
        return err(str(e))
    if p.is_file() and is_executable_target(p):
        return err("refusing to open executable/script files")
    g = await gate()
    return g or await win_call(_open_path, str(p))
