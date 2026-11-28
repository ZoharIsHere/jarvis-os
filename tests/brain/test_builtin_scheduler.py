import asyncio
import sqlite3

import pytest

from tests.brain.conftest import Recorder
from core.app.scheduler import MIN_SLEEP_S, Scheduler
from core.brain.snapshots import SnapshotCache
from core.memory.db import Database
from core.tools import builtin
from core.tools.executor import Executor
from core.tools.registry import REGISTRY, Tier

pytestmark = pytest.mark.asyncio


@pytest.fixture
def bound(bus, db):
    builtin.bind(bus, db)
    yield
    builtin.bind(None, None)


async def test_builtin_tiers():
    assert REGISTRY["set_setting"].tier is Tier.CONFIRM
    for n in ("show_panels", "remember", "recall", "get_time"):
        assert REGISTRY[n].tier is Tier.SAFE


async def test_show_panels_normalizes_and_publishes(bus, db, bound):
    rec = Recorder(bus, "ui.layout")
    ex = Executor(bus, db)
    r = await ex.execute("show_panels", {"mode": "weird", "accent": "pink", "panels": [
        {"type": "holo", "title": "T", "span": 9, "data": {"a": 1}}, "junk"]})
    await asyncio.sleep(0.05)
    assert r["ok"] and r["panels"] == 1
    layout = rec.of("ui.layout")[0]
    assert layout["mode"] == "custom" and layout["accent"] == "cyan"
    assert layout["panels"][0]["type"] == "text" and layout["panels"][0]["span"] == 1


async def test_remember_recall_roundtrip(bus, db, bound):
    ex = Executor(bus, db)
    await ex.execute("remember", {"text": "Zohar prefers grades on a 0-100 scale", "tags": "prefs"})
    await ex.execute("remember", {"text": "unrelated thing"})
    r = await ex.execute("recall", {"query": "grades scale"})
    assert [m["text"] for m in r["memories"]][0].startswith("Zohar prefers")


async def test_set_setting_needs_confirmation_and_protects_armed(bus, db, bound):
    ex = Executor(bus, db, confirm_timeout=0.1)
    ex.attach()
    assert (await ex.execute("set_setting", {"key": "local_model", "value": "x"}))["reason"] == "timeout"

    async def yes(d):
        await bus.publish("confirm.response", {"id": d["id"], "approved": True})
    bus.subscribe("confirm.request", yes)
    assert (await ex.execute("set_setting", {"key": "local_model", "value": "phi3"}))["ok"]
    assert db.get_setting("local_model") == "phi3"
    r = await ex.execute("set_setting", {"key": "armed", "value": False})
    assert r["ok"] is False and db.get_setting("armed") is True  # the model may never flip the kill switch


async def test_db_is_wal(tmp_path):
    d = Database(tmp_path / "w.db")
    assert d._exec("PRAGMA journal_mode").fetchone()[0] == "wal"
    tables = {r[0] for r in d._exec("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"messages", "memories", "audit", "settings", "cache"} <= tables


class Conn:
    def __init__(self, cid, always=False, ok=True):
        self.id, self.name, self.refresh_minutes, self.secrets, self.private = cid, cid, 30, [], False
        self.always_refresh = always
        self.calls, self.ok = 0, ok

    async def snapshot(self):
        self.calls += 1
        if not self.ok:
            raise RuntimeError("down")
        return {"n": self.calls}


def make_sched(bus, db, conns, clock):
    reg = {c.id: c for c in conns}
    return Scheduler(bus, SnapshotCache(db, reg), registry=reg, clock=lambda: clock["t"], idle_window_s=7200)


async def test_scheduler_idle_does_not_refresh(bus, db):
    import time
    clock = {"t": time.time()}
    c = Conn("notion")
    s = make_sched(bus, db, [c], clock)
    clock["t"] += 7201  # app unused for > 2h
    assert await s.tick() is None and c.calls == 0


async def test_scheduler_refreshes_when_active_and_never_polls_fast(bus, db):
    import time
    clock = {"t": time.time()}
    c = Conn("notion")
    s = make_sched(bus, db, [c], clock)
    delay = await s.tick()
    assert c.calls == 1 and delay >= MIN_SLEEP_S
    assert await s.tick() >= MIN_SLEEP_S and c.calls == 1  # fresh: no second refresh


async def test_scheduler_always_refresh_policy_runs_while_idle(bus, db):
    import time
    clock = {"t": time.time()}
    c, other = Conn("calendar", always=True), Conn("notion")
    s = make_sched(bus, db, [c, other], clock)
    clock["t"] += 10_000
    await s.tick()
    assert c.calls == 1 and other.calls == 0


async def test_scheduler_failure_backoff_not_a_hot_loop(bus, db):
    import time
    clock = {"t": time.time()}
    c = Conn("notion", ok=False)
    s = make_sched(bus, db, [c], clock)
    d = await s.tick()
    assert d >= MIN_SLEEP_S and c.calls == 1
    await s.tick()
    assert c.calls == 1  # not retried immediately
