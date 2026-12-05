"""SQLite storage for briefs: table brief(issue INTEGER PRIMARY KEY, generated_at TEXT, json TEXT)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.memory.db import Database

TZ = ZoneInfo("Asia/Jerusalem")
_DDL = "CREATE TABLE IF NOT EXISTS brief (issue INTEGER PRIMARY KEY, generated_at TEXT, json TEXT)"


def ensure(db: Database) -> None:
    db._exec(_DDL)


def _local_day(iso: str) -> str | None:
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return None
    d = d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)
    return d.date().isoformat()


def latest_row(db: Database) -> tuple[int, str, dict[str, Any]] | None:
    ensure(db)
    row = db._exec("SELECT issue, generated_at, json FROM brief ORDER BY issue DESC LIMIT 1").fetchone()
    if row is None:
        return None
    try:
        return int(row["issue"]), str(row["generated_at"]), json.loads(row["json"])
    except ValueError:
        return None


def latest(db: Database) -> dict[str, Any] | None:
    r = latest_row(db)
    return r[2] if r else None


def issue_for(db: Database, now: datetime) -> int:
    """`now` is the for_date reference time. Same morning as the latest brief (its for_date, or for old briefs
    its generated day): reuse the issue (a rebuild). New morning: latest + 1."""
    r = latest_row(db)
    if r is None:
        return 1
    day = r[2].get("for_date") if isinstance(r[2], dict) else None
    day = day or _local_day(r[1])
    now = now.replace(tzinfo=TZ) if now.tzinfo is None else now.astimezone(TZ)
    return r[0] if day == now.date().isoformat() else r[0] + 1


def save(db: Database, brief: dict[str, Any]) -> None:
    ensure(db)
    db._exec("INSERT OR REPLACE INTO brief(issue, generated_at, json) VALUES(?,?,?)",
             (int(brief["issue"]), str(brief["generated_at"]), json.dumps(brief, ensure_ascii=False)))


def age_hours(db: Database, now: datetime) -> float | None:
    r = latest_row(db)
    if r is None:
        return None
    try:
        d = datetime.fromisoformat(r[1])
    except ValueError:
        return None
    d = d.replace(tzinfo=TZ) if d.tzinfo is None else d
    return (now - d).total_seconds() / 3600
