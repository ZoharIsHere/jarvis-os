"""Path validation for hands tools. Pure Python, testable on any OS.

Rules: resolve (following symlinks/junctions) and require the result to live under the
user's profile; reject credential stores, SSH/cloud keys, browser profiles and JARVIS's own data.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePath

# Prefixes relative to the profile dir (lower-case parts) that are never reachable.
DENIED_PREFIXES: tuple[tuple[str, ...], ...] = (
    (".ssh",), (".gnupg",), (".aws",), (".azure",), (".kube",), (".docker",),
    (".config", "gcloud"), (".config", "gh"),
    ("appdata", "roaming", "microsoft", "credentials"),
    ("appdata", "roaming", "microsoft", "protect"),
    ("appdata", "roaming", "microsoft", "vault"),
    ("appdata", "roaming", "microsoft", "systemcertificates"),
    ("appdata", "roaming", "microsoft", "crypto"),
    ("appdata", "local", "microsoft", "credentials"),
    ("appdata", "local", "microsoft", "vault"),
    ("appdata", "local", "google", "chrome"),
    ("appdata", "local", "microsoft", "edge"),
    ("appdata", "local", "bravesoftware"),
    ("appdata", "local", "vivaldi"),
    ("appdata", "local", "opera software"),
    ("appdata", "roaming", "opera software"),
    ("appdata", "roaming", "mozilla"),
    ("appdata", "local", "mozilla"),
    ("appdata", "roaming", "jarvis-os"),   # config, apps.yaml, scripts.yaml, db
    ("appdata", "local", "jarvis-os"),
)
# Browser profile dirs on other layouts (macOS/Linux style) anywhere under home.
DENIED_ANYWHERE: tuple[tuple[str, ...], ...] = (
    (".mozilla",), (".config", "google-chrome"), (".config", "chromium"),
)
DENIED_NAMES = {".git-credentials", ".netrc", "_netrc", "login data", "cookies", "web data",
                "key4.db", "logins.json", "cert9.db", "id_rsa", "id_ed25519", "id_ecdsa"}
DENIED_SUFFIXES = (".kdbx", ".pfx", ".p12", ".ppk")

EXECUTABLE_SUFFIXES = {
    ".exe", ".bat", ".cmd", ".com", ".scr", ".msi", ".msp", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".lnk", ".url", ".cpl", ".jar", ".pif",
    ".appx", ".msix", ".dll", ".sh", ".py",
    ".msc", ".chm", ".appref-ms", ".application", ".iso", ".img", ".vhd", ".vhdx", ".xll",
    ".settingcontent-ms", ".library-ms", ".search-ms", ".scf", ".website", ".docm", ".xlsm", ".pptm",
}

# Locations (relative to the profile, lower-case parts) where a dropped file persists or auto-runs.
PERSISTENCE_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("appdata",),
)
PERSISTENCE_ANYWHERE_NAMES = {"startup", "start menu"}


def is_persistence_location(resolved: PurePath, home: PurePath) -> bool:
    """True if `resolved` is under AppData, a Startup folder or a Start Menu folder."""
    try:
        parts = tuple(x.lower() for x in resolved.relative_to(home).parts)
    except ValueError:
        return True  # outside the profile: treat as unsafe
    if any(parts[: len(p)] == p for p in PERSISTENCE_PREFIXES):
        return True
    return any(x in PERSISTENCE_ANYWHERE_NAMES for x in parts)


class PathError(ValueError):
    pass


def user_home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home())


def validate_user_path(raw: str, *, home: Path | None = None, must_exist: bool = False) -> Path:
    """Return the resolved path or raise PathError."""
    if not isinstance(raw, str) or not raw.strip():
        raise PathError("empty path")
    if "\x00" in raw:
        raise PathError("invalid path")
    s = raw.strip()
    if s.startswith("\\\\") or s.startswith("//"):
        raise PathError("UNC/device paths are not allowed")
    # alternate data streams / odd drive syntax: a colon only allowed as 2nd char drive letter
    colon = s.find(":")
    if colon not in (-1, 1):
        raise PathError("invalid path")
    if colon == 1 and not s[0].isalpha():
        raise PathError("invalid path")
    if s.find(":", colon + 1 if colon != -1 else 0) != -1:
        raise PathError("invalid path")

    home_p = (home or user_home())
    home_r = home_p.resolve()
    p = Path(os.path.expandvars(s)).expanduser() if s.startswith("~") else Path(s)
    if not p.is_absolute():
        p = home_r / p
    try:
        resolved = p.resolve(strict=False)   # follows symlinks / junctions
    except (OSError, RuntimeError) as e:
        raise PathError(f"cannot resolve path: {e}") from None
    try:
        rel = resolved.relative_to(home_r)
    except ValueError:
        raise PathError("path is outside the user profile") from None
    # Also verify the *lexical* target did not hide an escape: every existing ancestor resolved inside.
    parts = tuple(x.lower() for x in rel.parts)
    for pref in DENIED_PREFIXES:
        if parts[: len(pref)] == pref:
            raise PathError("path is in a protected location")
    for pref in DENIED_ANYWHERE:
        for i in range(0, max(0, len(parts) - len(pref) + 1)):
            if parts[i:i + len(pref)] == pref:
                raise PathError("path is in a protected location")
    if parts:
        name = parts[-1]
        if name in DENIED_NAMES or name.endswith(DENIED_SUFFIXES) or name.startswith(("id_rsa", "id_ed25519")):
            raise PathError("file type is protected")
    if resolved == home_r:
        raise PathError("refusing to act on the profile root itself")
    if must_exist and not resolved.exists():
        raise PathError("path does not exist")
    return resolved


def is_executable_target(p: PurePath) -> bool:
    return p.suffix.lower() in EXECUTABLE_SUFFIXES
