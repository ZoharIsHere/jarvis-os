"""Read-only settings accessor for plug-ins (senses, link, hands).

Plug-ins must not create the database themselves, so this returns the default until the
core has opened the process-wide database (core.memory.db.get_db / set_db).
"""
from __future__ import annotations

from typing import Any


def get_setting(key: str, default: Any = None) -> Any:
    from core.memory import db as _db_mod

    d = _db_mod._db
    if d is None:
        return default
    try:
        v = d.get_setting(key)
    except Exception:
        return default
    return default if v is None else v
