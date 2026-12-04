"""Connectors package. `load_all()` imports every connector module so each registers itself."""
from __future__ import annotations

import importlib
import logging

MODULES = ["notion", "garmin", "calendar", "lemida", "mashov", "inbar", "realit", "weather", "gmail"]


def load_all() -> None:
    for m in MODULES:
        try:
            importlib.import_module(f"core.connectors.{m}")
        except Exception:  # a broken connector must never take the core down
            logging.getLogger(__name__).exception("connector %s failed to load", m)
