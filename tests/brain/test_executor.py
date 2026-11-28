import asyncio
import sqlite3

import pytest

from core.tools.executor import Executor
from core.tools.registry import Tier, ToolSpec

pytestmark = pytest.mark.asyncio


def make(registry, name, tier, *, tags=None, fn=None, private=False, summary=None):
    calls = []

    async def default(**args):
        calls.append(args)
        return {"ok": True, "echo": args}

    registry[name] = ToolSpec(name, tier, "test tool", {"type": "object", "properties": {}}, private,
                              fn or default, summary, tags or [])
    return calls


@pytest.fixture
def setup(bus, db):
    reg: dict = {}
    ex = Executor(bus, db, confirm_timeout=0.2, registry=reg)
    ex.attach()
    return ex, reg


def auto_answer(bus, approved, seen=None):
    async def on_req(d):
        if seen is not None:
            seen.append(d)
        await bus.publish("confirm.response", {"id": d["id"], "approved": approved})
    bus.subscribe("confirm.request", on_req)


async def test_safe_runs_and_is_audited(setup, db):
    ex, reg = setup
    calls = make(reg, "t_safe", Tier.SAFE)
    r = await ex.execute("t_safe", {"a": 1})
    assert r["ok"] and calls == [{"a": 1}]
    assert db.audit_rows(1)[0]["outcome"] == "ok"


async def test_blocked_never_runs(setup, db):
    ex, reg = setup
    calls = make(reg, "t_blocked", Tier.BLOCKED)
    r = await ex.execute("t_blocked", {})
    assert not r["ok"] and calls == []
    assert db.audit_rows(1)[0]["outcome"] == "blocked"


async def test_unknown_tool(setup):
    ex, _ = setup
    assert (await ex.execute("nope", {}))["ok"] is False


async def test_confirm_approved_runs(setup, bus):
    ex, reg = setup
    calls = make(reg, "t_conf", Tier.CONFIRM, summary=lambda a: f"Send message to {a['to']}")
    seen = []
    auto_answer(bus, True, seen)
    r = await ex.execute("t_conf", {"to": "dad"})
    assert r["ok"] and len(calls) == 1
    assert seen[0]["tool"] == "t_conf" and seen[0]["risk"] == "medium"
    assert seen[0]["summary"] == "Send message to dad"


async def test_confirm_denied_does_not_run(setup, bus, db):
    ex, reg = setup
    calls = make(reg, "t_conf", Tier.CONFIRM)
    auto_answer(bus, False)
    r = await ex.execute("t_conf", {})
    assert r == {"ok": False, "error": "denied", "reason": "user_denied"} and calls == []
    assert db.audit_rows(1)[0]["outcome"] == "denied:user_denied"


async def test_confirm_defaults_to_deny_on_timeout(setup, bus):
    from tests.brain.conftest import Recorder
    rec = Recorder(bus, "confirm.request", "toast")
    ex, reg = setup
    calls = make(reg, "t_conf", Tier.CONFIRM)
    r = await ex.execute("t_conf", {})  # nobody answers
    assert r["reason"] == "timeout" and calls == []
    await asyncio.sleep(0.05)
    assert rec.of("confirm.request")[0]["tool"] == "t_conf"
    assert "timed out" in rec.of("toast")[0]["text"]


async def test_confirm_only_literal_true_approves(setup, bus):
    ex, reg = setup
    calls = make(reg, "t_conf", Tier.CONFIRM)

    async def on_req(d):
        await bus.publish("confirm.response", {"id": d["id"], "approved": "yes"})
    bus.subscribe("confirm.request", on_req)
    assert (await ex.execute("t_conf", {}))["ok"] is False and calls == []


async def test_confirm_response_with_wrong_id_ignored(setup, bus):
    ex, reg = setup
    calls = make(reg, "t_conf", Tier.CONFIRM)

    async def on_req(d):
        await bus.publish("confirm.response", {"id": "forged", "approved": True})
    bus.subscribe("confirm.request", on_req)
    r = await ex.execute("t_conf", {})
    assert r["reason"] == "timeout" and calls == []


async def test_confirm_summary_carries_untrusted_provenance(setup, bus):
    ex, reg = setup
    make(reg, "t_conf", Tier.CONFIRM)
    seen = []
    auto_answer(bus, True, seen)
    await ex.execute("t_conf", {"x": 1}, provenance=["connector:notion", "tool:web"])
    assert "connector:notion" in seen[0]["summary"] and "untrusted" in seen[0]["summary"]
    assert seen[0]["risk"] == "high"


async def test_kill_switch_blocks_tagged_tools(setup, db):
    ex, reg = setup
    c1 = make(reg, "t_hand", Tier.SAFE, tags=["hands"])
    c2 = make(reg, "t_gest", Tier.SAFE, tags=["gauntlet"])
    c3 = make(reg, "t_link", Tier.SAFE, tags=["link"])
    c4 = make(reg, "t_plain", Tier.SAFE)
    db.set_setting("armed", False)
    for n in ("t_hand", "t_gest", "t_link"):
        assert (await ex.execute(n, {}))["ok"] is False
    assert (await ex.execute("t_plain", {}))["ok"] is True
    assert c1 == c2 == c3 == [] and len(c4) == 1
    db.set_setting("armed", True)
    assert (await ex.execute("t_hand", {}))["ok"] is True


async def test_kill_switch_thrown_during_confirmation(setup, bus, db):
    ex, reg = setup
    calls = make(reg, "t_hand", Tier.CONFIRM, tags=["hands"])

    async def on_req(d):
        db.set_setting("armed", False)
        await bus.publish("confirm.response", {"id": d["id"], "approved": True})
    bus.subscribe("confirm.request", on_req)
    assert (await ex.execute("t_hand", {}))["ok"] is False and calls == []


async def test_rate_limit(setup, db):
    ex, reg = setup
    make(reg, "t_safe", Tier.SAFE)
    db.set_setting("rate_limit_per_min", 3)
    results = [(await ex.execute("t_safe", {}))["ok"] for _ in range(5)]
    assert results == [True, True, True, False, False]


async def test_tool_exception_is_contained_and_redacted(setup):
    ex, reg = setup

    async def boom(**_):
        raise RuntimeError("failed with key AIza" + "x" * 30)
    make(reg, "t_boom", Tier.SAFE, fn=boom)
    r = await ex.execute("t_boom", {})
    assert r["ok"] is False and "AIzaxxxx" not in r["error"]


async def test_schema_validation(setup):
    ex, reg = setup
    reg["t_v"] = ToolSpec("t_v", Tier.SAFE, "d", {"type": "object", "properties": {"n": {"type": "integer"}},
                                                   "required": ["n"]}, False,
                          lambda **a: asyncio.sleep(0, {"ok": True}), None, [])
    assert (await ex.execute("t_v", {}))["ok"] is False
    assert (await ex.execute("t_v", {"n": 2}))["ok"] is True


async def test_audit_is_append_only(db):
    db.audit("x", "ok")
    with pytest.raises(sqlite3.DatabaseError):
        db._exec("UPDATE audit SET outcome='tampered'")
    with pytest.raises(sqlite3.DatabaseError):
        db._exec("DELETE FROM audit")
    assert db.audit_rows()[0]["outcome"] == "ok"
