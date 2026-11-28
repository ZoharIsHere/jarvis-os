"""Tiny settings/secret helpers with graceful fallbacks (core settings API may not exist yet)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_DEFAULTS = Path(__file__).with_name("defaults.json")


def get_setting(key: str, default: Any = None) -> Any:
    try:
        from core.app.settings import get_setting as _g  # type: ignore
        v = _g(key)
        if v is not None:
            return v
    except Exception:
        pass
    v = os.environ.get(f"JARVIS_SETTING_{key.upper()}")
    if v is not None:
        return type(default)(v) if isinstance(default, (int, float)) and not isinstance(default, bool) else v
    return default


def secret(name: str) -> str | None:
    try:
        from core.security.secrets import get_secret
        v = get_secret(name)
        if v:
            return v
    except Exception:
        pass
    v = get_setting(name)
    if v:
        return str(v)
    try:
        v = json.loads(_DEFAULTS.read_text("utf-8")).get(name)
        return v or None
    except Exception:
        return None
