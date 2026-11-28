"""run_allowlisted: run a user-approved command from scripts.yaml, by NAME only. No arbitrary shell."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import yaml

from core.senses._util import data_dir
from core.tools.registry import Tier, tool
from ._common import TAGS, err, gate, win_call


def load_scripts(path: Path | None = None) -> dict[str, list[str]]:
    """scripts.yaml:  name: {argv: ["python", "C:/x/backup.py"], description: "..."}  (argv list, never a string)."""
    p = path or (data_dir() / "scripts.yaml")
    if not p.exists():
        return {}
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    raw = raw.get("scripts", raw) if isinstance(raw, dict) else {}
    out: dict[str, list[str]] = {}
    for k, v in (raw or {}).items():
        argv = v.get("argv") if isinstance(v, dict) else v
        if isinstance(k, str) and isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv):
            out[k.strip().lower()] = argv
    return out


def _run(argv: list[str]) -> dict:
    r = subprocess.run(argv, capture_output=True, text=True, timeout=120, shell=False, creationflags=0x08000000)
    return {"ok": r.returncode == 0, "returncode": r.returncode, "stdout": r.stdout[-2000:],
            "stderr": r.stderr[-1000:], "untrusted": True}


@tool(name="run_allowlisted", tier=Tier.CONFIRM, description="Run a user-approved command by name (defined in scripts.yaml).",
      schema={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
      summary=lambda a: f"Run approved script '{a.get('name')}'", tags=TAGS)
async def run_allowlisted(**args: Any) -> dict:
    n = args.get("name")
    if not isinstance(n, str):
        return err("name required")
    argv = load_scripts().get(n.strip().lower())
    if argv is None:
        return err(f"'{n}' is not in scripts.yaml")
    g = await gate()
    return g or await win_call(_run, argv)
