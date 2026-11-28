"""gestures.yaml loading, validation and hot-reload."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from ._util import data_dir

DEFAULT_FILE = Path(__file__).with_name("gestures.default.yaml")
ACTION_TYPES = {"wake", "tool", "say", "publish"}
KNOWN_GESTURES = {"repulsor", "pinch_volume", "pinch_seek", "swipe_left", "swipe_right", "swipe_up",
                  "point_hold", "fist_hold", "snap"}


def user_file() -> Path:
    return data_dir() / "gestures.yaml"


def ensure_user_file() -> Path:
    p = user_file()
    if not p.exists():
        shutil.copyfile(DEFAULT_FILE, p)
    return p


def _load_default() -> dict[str, Any]:
    return yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))


def parse(raw: Any) -> dict[str, Any]:
    """Validate raw yaml into {'params','gestures','errors'}; bad entries fall back to defaults."""
    default = _load_default()
    errors: list[str] = []
    params = dict(default.get("params", {}))
    gestures = {k: dict(v) for k, v in default["gestures"].items()}
    if not isinstance(raw, dict):
        return {"params": params, "gestures": gestures, "errors": ["top level must be a mapping"]}
    p = raw.get("params")
    if isinstance(p, dict):
        for k, v in p.items():
            if isinstance(v, (int, float, bool)):
                params[k] = v
            else:
                errors.append(f"params.{k}: must be a number/bool")
    g = raw.get("gestures")
    if isinstance(g, dict):
        for name, cfg in g.items():
            if name not in KNOWN_GESTURES:
                errors.append(f"unknown gesture '{name}'")
                continue
            if not isinstance(cfg, dict):
                errors.append(f"{name}: must be a mapping")
                continue
            merged = {**gestures[name], **{k: v for k, v in cfg.items() if k in ("enabled", "cooldown_s", "action")}}
            act = merged.get("action")
            if not isinstance(act, dict) or act.get("type") not in ACTION_TYPES:
                errors.append(f"{name}: invalid action; keeping default")
                merged["action"] = gestures[name]["action"]
            elif act["type"] == "tool" and not isinstance(act.get("name"), str):
                errors.append(f"{name}: tool action needs a name; keeping default")
                merged["action"] = gestures[name]["action"]
            gestures[name] = merged
    return {"params": params, "gestures": gestures, "errors": errors}


class ConfigWatcher:
    """Reload gestures.yaml when its mtime changes. Never raises; keeps the last good config."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or ensure_user_file()
        self._mtime = -1.0
        self.config: dict[str, Any] = parse(None)

    def poll(self) -> bool:
        """Return True if a (re)load happened."""
        try:
            m = self.path.stat().st_mtime
        except OSError:
            return False
        if m == self._mtime:
            return False
        self._mtime = m
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except Exception as e:
            self.config = {**self.config, "errors": [f"yaml error: {e}"]}
            return True
        self.config = parse(raw)
        return True

    def enabled(self) -> set[str]:
        return {n for n, c in self.config["gestures"].items() if c.get("enabled", True)}

    def engine_params(self) -> dict[str, Any]:
        prm = dict(self.config["params"])
        cd = {n: float(c["cooldown_s"]) for n, c in self.config["gestures"].items()
              if isinstance(c.get("cooldown_s"), (int, float))}
        prm["cooldowns"] = cd
        return prm
