"""open_app (allowlist) and open_url (http/https only)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from core.senses._util import data_dir
from core.tools.registry import Tier, tool
from ._common import TAGS, err, gate, win_call

# name -> keywords that must appear in a Start Menu shortcut stem, plus fallbacks (uri / exe paths).
BUILTIN_APPS: dict[str, dict[str, Any]] = {
    "chrome": {"match": ["google chrome"], "exe": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                                                   r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"]},
    "spotify": {"match": ["spotify"], "uri": "spotify:"},
    "vs code": {"match": ["visual studio code"], "aliases": ["vscode", "code", "visual studio code"],
                "exe": [r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"]},
    "notion": {"match": ["notion"], "exe": [r"%LocalAppData%\Programs\Notion\Notion.exe"]},
    "discord": {"match": ["discord"]},
    "file explorer": {"match": [], "aliases": ["explorer", "files"], "uri": "shell:MyComputerFolder"},
    "calculator": {"match": ["calculator"], "aliases": ["calc"], "uri": "ms-calculator:"},
    "steam": {"match": ["steam"], "uri": "steam:"},
    "edge": {"match": ["microsoft edge"], "aliases": ["microsoft edge"]},
    "firefox": {"match": ["firefox"]},
    "notepad": {"match": ["notepad"], "uri": None, "exe": [r"%WinDir%\System32\notepad.exe"]},
    "settings": {"match": [], "uri": "ms-settings:"},
    "task manager": {"match": [], "aliases": ["taskmgr"], "exe": [r"%WinDir%\System32\Taskmgr.exe"]},
    "obsidian": {"match": ["obsidian"]},
    "whatsapp": {"match": ["whatsapp"]},
    "zoom": {"match": ["zoom"]},
}

# Never launchable, even if someone lists them in apps.yaml.
SHELL_DENYLIST = {"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "wt", "wt.exe",
                  "windows terminal", "terminal", "regedit", "regedit.exe", "mmc", "mmc.exe", "wscript",
                  "cscript", "mshta", "bash", "wsl", "rundll32", "conhost", "msiexec", "run"}


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def canonical_name(name: str) -> str | None:
    n = _norm(name)
    for key, meta in BUILTIN_APPS.items():
        if n == key or n in [_norm(a) for a in meta.get("aliases", [])]:
            return key
    return None


def load_apps_yaml(path: Path | None = None) -> dict[str, str]:
    """apps.yaml: `name: "C:\\path\\app.exe"` or `name: {target: ...}`. Missing file -> {}."""
    p = path or (data_dir() / "apps.yaml")
    if not p.exists():
        return {}
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        raw = raw.get("apps", raw)
    if not isinstance(raw, dict):
        return {}
    for k, v in raw.items():
        t = v.get("target") if isinstance(v, dict) else v
        if isinstance(k, str) and isinstance(t, str) and t.strip():
            out[_norm(k)] = t.strip()
    return out


def _target_is_shell(target: str) -> bool:
    base = os.path.basename(target.replace("\\", "/")).lower()
    return base in SHELL_DENYLIST or _norm(target) in SHELL_DENYLIST


def resolve_app(name: str, *, start_menu: dict[str, str] | None = None,
                user_apps: dict[str, str] | None = None, exists=os.path.exists) -> str | None:
    """Return a launch target for an allowlisted app name, or None if not allowed/not found.

    `start_menu` maps lower-case shortcut stem -> full .lnk path.
    """
    n = _norm(name)
    if not n or n in SHELL_DENYLIST:
        return None
    user_apps = user_apps or {}
    if n in user_apps:
        t = user_apps[n]
        return None if _target_is_shell(t) else t
    key = canonical_name(n)
    if key is None:
        return None
    meta = BUILTIN_APPS[key]
    sm = start_menu or {}
    for kw in meta.get("match", []):
        for stem, lnk in sm.items():
            if kw in stem:
                return lnk
    for exe in meta.get("exe", []):
        p = os.path.expandvars(exe)
        if exists(p):
            return p
    return meta.get("uri") or None


def scan_start_menu() -> dict[str, str]:
    out: dict[str, str] = {}
    roots = [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            out.setdefault(lnk.stem.lower(), str(lnk))
    return out


def allowed_app_names() -> list[str]:
    return sorted(set(BUILTIN_APPS) | set(load_apps_yaml()))


def _open(target: str) -> dict:
    os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606 - allowlisted target only
    return {"opened": target if not target.lower().startswith(("http", "shell:")) else target}


@tool(name="open_app", tier=Tier.SAFE, description="Open an allowlisted application by name "
      "(Chrome, Spotify, VS Code, Notion, Discord, File Explorer, Calculator, Steam, plus apps.yaml entries).",
      schema={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}, tags=TAGS)
async def open_app(**args: Any) -> dict:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        return err("name required")
    user_apps = load_apps_yaml()
    # allowlist enforcement is platform independent
    if _norm(name) in SHELL_DENYLIST or (_norm(name) not in user_apps and canonical_name(name) is None):
        return err(f"'{name}' is not in the app allowlist")
    g = await gate()
    if g:
        return g
    import asyncio
    sm = await asyncio.to_thread(scan_start_menu)
    target = resolve_app(name, start_menu=sm, user_apps=user_apps)
    if not target:
        return err(f"'{name}' is allowlisted but was not found on this PC")
    return await win_call(_open, target)


def validate_url(url: Any) -> str:
    if not isinstance(url, str):
        raise ValueError("url must be a string")
    u = url.strip()
    if len(u) > 2048 or re.search(r"[\s\x00-\x1f]", u):
        raise ValueError("invalid url")
    p = urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("only http/https URLs are allowed")
    if p.username or p.password or "@" in (p.netloc or ""):
        raise ValueError("credentials in URLs are not allowed")
    # Browsers apply WHATWG parsing (\\ becomes /, %-decoding, IDN); urlparse does not. Refuse anything
    # where the two could disagree about the host, so the allowlist can't be fooled.
    if "\\" in u or "%" in (p.netloc or "") or not (p.netloc or "").isascii():
        raise ValueError("ambiguous URL host")
    return u


def _open_url(u: str) -> dict:
    import webbrowser
    webbrowser.open(u, new=2)
    return {"url": u}


def host_allowed(host: str, allowlist: Any) -> bool:
    host = (host or "").lower().rstrip(".")
    if not isinstance(allowlist, (list, tuple)):
        return False
    for d in allowlist:
        d = str(d).strip().lower().lstrip(".")
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def open_url_confirm_reason(args: dict[str, Any], get_setting: Any) -> str | None:
    """open_url is automatic only for plain allowlisted-host URLs; a query/fragment can smuggle data out."""
    try:
        u = validate_url(args.get("url"))
    except ValueError:
        return "invalid url"
    p = urlparse(u)
    if p.query or p.fragment or "?" in u or "#" in u:
        return "URL carries a query string or fragment (possible data exfiltration)"
    if not host_allowed(p.hostname or "", get_setting("url_allowlist")):
        return f"host '{p.hostname}' is not in the URL allowlist"
    return None


@tool(name="open_url", tier=Tier.SAFE, description="Open an http(s) URL in the default browser. "
      "Non-allowlisted hosts and URLs with query strings/fragments need user confirmation.",
      schema={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}, tags=TAGS,
      summary=lambda a: f"Open URL in the browser: {str(a.get('url'))[:300]}",
      confirm_if=open_url_confirm_reason)
async def open_url(**args: Any) -> dict:
    try:
        u = validate_url(args.get("url"))
    except ValueError as e:
        return err(str(e))
    g = await gate()
    if g:
        return g
    return await win_call(_open_url, u)
