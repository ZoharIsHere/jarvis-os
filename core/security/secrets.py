"""Secret storage. Frozen API: get_secret / set_secret / has_secret / delete_secret. Backed by OS keyring."""
from __future__ import annotations
import os

SERVICE = "jarvis-os"


def _kr():
    import keyring  # lazy
    return keyring


def get_secret(name: str) -> str | None:
    if os.environ.get("JARVIS_TEST_SECRETS") == "1":
        return os.environ.get(f"JARVIS_SECRET_{name}")
    return _kr().get_password(SERVICE, name)


def set_secret(name: str, value: str) -> None:
    if os.environ.get("JARVIS_TEST_SECRETS") == "1":
        os.environ[f"JARVIS_SECRET_{name}"] = value
        return
    _kr().set_password(SERVICE, name, value)


def has_secret(name: str) -> bool:
    return bool(get_secret(name))


def delete_secret(name: str) -> None:
    if os.environ.get("JARVIS_TEST_SECRETS") == "1":
        os.environ.pop(f"JARVIS_SECRET_{name}", None)
        return
    try:
        _kr().delete_password(SERVICE, name)
    except Exception:
        pass
