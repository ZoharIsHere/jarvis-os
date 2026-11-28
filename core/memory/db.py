"""SQLite (WAL) persistence: messages, memories, audit (append-only), settings, cache."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL NOT NULL,
    role      TEXT NOT NULL,
    content   TEXT NOT NULL,
    source    TEXT,
    private   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS memories (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL NOT NULL,
    text      TEXT NOT NULL,
    tags      TEXT NOT NULL DEFAULT '',
    origin    TEXT NOT NULL DEFAULT 'model',
    private   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    tool        TEXT NOT NULL,
    tier        TEXT,
    outcome     TEXT NOT NULL,
    caller      TEXT,
    args        TEXT,
    provenance  TEXT,
    detail      TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    key    TEXT PRIMARY KEY,
    ts     REAL NOT NULL,
    value  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
"""

DEFAULT_SETTINGS: dict[str, Any] = {
    "local_model": "qwen3:4b",
    "cloud_model": "gemini-2.5-flash",
    "groq_model": "llama-3.3-70b-versatile",
    "ollama_url": "http://127.0.0.1:11434",
    "router_mode": "auto",  # auto | local | cloud
    "armed": True,
    "url_allowlist": ["google.com", "youtube.com", "github.com", "notion.so", "lemida.biu.ac.il", "biu.ac.il",
                      "web.mashov.info", "calendar.google.com", "wikipedia.org"],
}


def data_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        p = Path(override)
    else:
        from platformdirs import user_data_dir
        p = Path(user_data_dir("jarvis-os", appauthor=False, roaming=True))
    p.mkdir(parents=True, exist_ok=True)
    return p


class Database:
    """Thread-safe single-connection wrapper. Operations are tiny, so they run inline."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(memories)").fetchall()}
        if "private" not in cols:  # databases created before the private flag existed
            self._conn.execute("ALTER TABLE memories ADD COLUMN private INTEGER NOT NULL DEFAULT 0")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    # ---- settings -------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._exec("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is not None:
            try:
                return json.loads(row["value"])
            except ValueError:
                return default
        if default is not None:
            return default
        return DEFAULT_SETTINGS.get(key)

    def set_setting(self, key: str, value: Any) -> None:
        self._exec("INSERT INTO settings(key,value) VALUES(?,?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (key, json.dumps(value)))

    def all_settings(self) -> dict[str, Any]:
        out = dict(DEFAULT_SETTINGS)
        for r in self._exec("SELECT key,value FROM settings").fetchall():
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                pass
        return out

    # ---- messages -------------------------------------------------------
    def add_message(self, role: str, content: str, *, source: str | None = None,
                    private: bool = False) -> int:
        cur = self._exec("INSERT INTO messages(ts,role,content,source,private) VALUES(?,?,?,?,?)",
                         (time.time(), role, content, source, int(private)))
        return int(cur.lastrowid)

    def recent_messages(self, limit: int = 12) -> list[dict[str, Any]]:
        rows = self._exec("SELECT role,content,source,private,ts FROM messages "
                          "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ---- memories -------------------------------------------------------
    def add_memory(self, text: str, tags: str = "", origin: str = "model", private: bool = False) -> int:
        cur = self._exec("INSERT INTO memories(ts,text,tags,origin,private) VALUES(?,?,?,?,?)",
                         (time.time(), text, tags, origin, int(private)))
        return int(cur.lastrowid)

    def search_memories(self, query: str, limit: int = 8, include_private: bool = False) -> list[dict[str, Any]]:
        """Private rows are returned only when the caller is in a private (local-only) turn."""
        terms = [t for t in query.lower().split() if len(t) > 1][:8]
        if not terms:
            rows = self._exec("SELECT * FROM memories WHERE (?1 OR private=0) ORDER BY id DESC LIMIT ?2",
                              (int(include_private), limit)).fetchall()
            return [dict(r) for r in rows]
        clause = " OR ".join("(lower(text) LIKE ? ESCAPE '\\' OR lower(tags) LIKE ? ESCAPE '\\')" for _ in terms)
        params: list[Any] = []
        for t in terms:
            like = "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [like, like]
        rows = self._exec(f"SELECT * FROM memories WHERE ({clause}) AND (? OR private=0) "
                          "ORDER BY id DESC LIMIT 100", tuple(params) + (int(include_private),)).fetchall()
        scored = []
        for r in rows:
            hay = (r["text"] + " " + r["tags"]).lower()
            scored.append((sum(t in hay for t in terms), r["id"], dict(r)))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [s[2] for s in scored[:limit]]

    # ---- audit ----------------------------------------------------------
    def audit(self, tool: str, outcome: str, *, tier: str | None = None, caller: str | None = None,
              args: str | None = None, provenance: str | None = None, detail: str | None = None) -> None:
        self._exec("INSERT INTO audit(ts,tool,tier,outcome,caller,args,provenance,detail) "
                   "VALUES(?,?,?,?,?,?,?,?)",
                   (time.time(), tool, tier, outcome, caller, args, provenance, detail))

    def audit_rows(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._exec("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---- cache ----------------------------------------------------------
    def cache_get(self, key: str) -> tuple[float, Any] | None:
        row = self._exec("SELECT ts,value FROM cache WHERE key=?", (key,)).fetchone()
        if row is None:
            return None
        try:
            return float(row["ts"]), json.loads(row["value"])
        except ValueError:
            return None

    def cache_put(self, key: str, value: Any) -> None:
        self._exec("INSERT INTO cache(key,ts,value) VALUES(?,?,?) "
                   "ON CONFLICT(key) DO UPDATE SET ts=excluded.ts, value=excluded.value",
                   (key, time.time(), json.dumps(value, default=str)))


_db: Database | None = None
_db_lock = threading.Lock()


def get_db() -> Database:
    global _db
    with _db_lock:
        if _db is None:
            _db = Database(data_dir() / "jarvis.db")
        return _db


def set_db(db: Database | None) -> None:
    """Replace the process-wide database (tests, app bootstrap)."""
    global _db
    with _db_lock:
        _db = db


def reset_db() -> None:
    global _db
    with _db_lock:
        if _db is not None:
            _db.close()
        _db = None
