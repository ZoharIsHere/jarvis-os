"""H2: private memories never reach a non-private (cloud-capable) turn."""
import sqlite3

import pytest

from core.memory.db import Database
from core.tools import builtin
from core.tools.context import TURN_PRIVATE
from core.tools.executor import Executor


@pytest.fixture
def bound(bus, db):
    builtin.bind(bus, db)
    yield
    builtin.bind(None, None)


async def test_remember_stores_turn_privacy_and_recall_filters(bound, db):
    t = TURN_PRIVATE.set(True)
    try:
        r = await builtin.remember("math grade is 62 in algebra")
    finally:
        TURN_PRIVATE.reset(t)
    assert r["private"] is True
    await builtin.remember("likes espresso")
    pub = await builtin.recall("grade espresso")
    assert [m["text"] for m in pub["memories"]] == ["likes espresso"] and "private" not in pub
    assert (await builtin.recall("grade"))["memories"] == []
    t = TURN_PRIVATE.set(True)
    try:
        priv = await builtin.recall("grade espresso")
    finally:
        TURN_PRIVATE.reset(t)
    assert len(priv["memories"]) == 2 and priv["private"] is True


def test_empty_query_also_filters(db):
    db.add_memory("secret", private=True)
    db.add_memory("open")
    assert [r["text"] for r in db.search_memories("", 10)] == ["open"]
    assert len(db.search_memories("", 10, include_private=True)) == 2


def test_migration_adds_column_to_existing_db(tmp_path):
    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, text TEXT NOT NULL, "
              "tags TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT 'model')")
    c.execute("INSERT INTO memories(ts,text) VALUES (1,'legacy fact')")
    c.commit(); c.close()
    d = Database(p)
    assert d.search_memories("legacy")[0]["private"] == 0
    d.add_memory("new", private=True)
    assert [r["text"] for r in d.search_memories("new")] == []
    d.close()
    Database(p).close()  # idempotent


async def test_private_recall_makes_turn_private_in_agent(bus, db, bound):
    import respx
    from core.brain.agent import Agent, Turn
    from core.brain.router import Router
    from core.brain.snapshots import SnapshotCache

    db.add_memory("grade 62", private=True)
    agent = Agent(bus, db, Router(bus, db, get_secret=lambda n: None), Executor(bus, db), SnapshotCache(db))
    turn = Turn("recall my grade", "keyboard", private=True)
    turn.offered = {"recall"}
    out = await agent._run_tool(turn, "recall", {"query": "grade"})
    assert "grade 62" in out and turn.private is True
    turn2 = Turn("recall my grade", "keyboard")
    turn2.offered = {"recall"}
    out2 = await agent._run_tool(turn2, "recall", {"query": "grade"})
    assert "grade 62" not in out2 and turn2.private is False
    # remember during a private turn is stored private
    turn3 = Turn("x", "keyboard", private=True)
    turn3.offered = {"remember"}
    await agent._run_tool(turn3, "remember", {"text": "secret thing"})
    assert db.search_memories("secret")[0:0] == [] and db.search_memories("secret", include_private=True)[0]["private"] == 1
