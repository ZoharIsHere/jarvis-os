import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from core.briefing import checks, delivery, service, store
from core.briefing.compiler import Context
from core.link import crypto, pairing
from core.security.secrets import set_secret

TZ = ZoneInfo("Asia/Jerusalem")
KEY = bytes(range(32))


def brief(issue, when, checklist=None):
    return {"v": 1, "issue": issue, "generated_at": when.isoformat(timespec="seconds"), "opening": "x",
            "checklist": checklist or []}


def test_issue_numbering(db):
    d1 = datetime(2026, 12, 4, 1, 30, tzinfo=TZ)
    assert store.issue_for(db, d1) == 1
    store.save(db, brief(1, d1))
    assert store.issue_for(db, d1 + timedelta(hours=8)) == 1        # same day: rebuild keeps the issue
    assert store.issue_for(db, d1 + timedelta(days=1)) == 2         # new day increments
    store.save(db, brief(2, d1 + timedelta(days=1)))
    assert store.latest(db)["issue"] == 2
    assert db._exec("SELECT COUNT(*) c FROM brief").fetchone()["c"] == 2


def test_last_due_and_is_due(db, bus):
    svc = service.BriefService(db, bus)
    now = datetime(2026, 12, 4, 21, 0, tzinfo=TZ)
    assert service.last_due(now) == datetime(2026, 12, 4, 20, 45, tzinfo=TZ)
    assert service.last_due(now.replace(hour=20, minute=0)) == datetime(2026, 12, 4, 19, 45, tzinfo=TZ)
    assert service.last_due(now.replace(hour=9)) == datetime(2026, 12, 3, 20, 45, tzinfo=TZ)
    assert service.next_due(now.replace(hour=9)) == datetime(2026, 12, 4, 19, 45, tzinfo=TZ)
    assert svc.is_due(now) and svc.is_due(now, startup=True)                    # nothing stored
    store.save(db, {**brief(1, datetime(2026, 12, 4, 19, 45, 5, tzinfo=TZ)), "for_date": "2026-12-05"})
    assert svc.is_due(now)                                                       # the 20:45 slot passed since 19:45
    assert not svc.is_due(now, startup=True)                                     # tomorrow's brief exists
    assert not svc.is_due(now, since=now)                                        # slot passed before the loop started
    store.save(db, {**brief(1, datetime(2026, 12, 4, 20, 45, 9, tzinfo=TZ)), "for_date": "2026-12-05"})
    assert not svc.is_due(now)
    assert not svc.is_due(datetime(2026, 12, 5, 9, 0, tzinfo=TZ), startup=True)  # PC on in the morning: today's exists
    assert svc.is_due(datetime(2026, 12, 5, 16, 0, tzinfo=TZ), startup=True)     # afternoon: next morning's is missing
    assert svc.is_due(datetime(2026, 12, 5, 19, 50, tzinfo=TZ))                  # next evening slot


def test_slots_from_settings(db, bus):
    svc = service.BriefService(db, bus)
    assert svc.slots() == [(19, 45), (20, 45)]
    db.set_setting("brief_build_time", "18:10")
    db.set_setting("brief_rebuild_time", "bogus")
    assert svc.slots() == [(18, 10), (20, 45)]


def test_channel_and_encryption_fixed_key():
    ch = delivery.drop_channel(KEY)
    assert ch == hashlib.sha256(b"brief:" + KEY).hexdigest()[:40] and len(ch) == 40
    assert ch == delivery.drop_channel(bytes(range(32)))
    assert ch != crypto.channel_name(KEY)
    env = delivery.seal({"issue": 5, "opening": "שלום"}, KEY, ts=1_800_000_000, msg_id="abc")
    assert set(env) == {"n", "c"} and "שלום" not in json.dumps(env)
    codec = crypto.Codec(KEY, clock=lambda: 1_800_000_010)
    m = codec.open(env)
    assert m.type == "brief" and m.data == {"issue": 5, "opening": "שלום"} and m.id == "abc" and m.ts == 1_800_000_000


def paired(monkeypatch=None):
    set_secret(pairing.PAIR_SECRET, crypto.key_to_b64url(KEY))
    set_secret("SUPABASE_URL", "https://x.supabase.test")
    set_secret("SUPABASE_ANON_KEY", "anon-key")


async def test_delivery_posts_rpc():
    paired()
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert await delivery.deliver({"issue": 9, "opening": "x"}, http=c)
    r = seen[0]
    assert str(r.url) == "https://x.supabase.test/rest/v1/rpc/brief_put"
    assert r.headers["apikey"] == "anon-key" and r.headers["authorization"] == "Bearer anon-key"
    body = json.loads(r.content)
    assert body["p_channel"] == delivery.drop_channel(KEY) and set(body["p_env"]) == {"n", "c"}


async def test_delivery_retries_then_gives_up():
    paired()
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    async def nosleep(_):
        pass
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert not await delivery.deliver({"issue": 1}, http=c, sleep=nosleep)
    assert len(calls) == 3
    calls.clear()

    def flaky(req):
        calls.append(1)
        return httpx.Response(500) if len(calls) == 1 else httpx.Response(200)
    async with httpx.AsyncClient(transport=httpx.MockTransport(flaky)) as c:
        assert await delivery.deliver({"issue": 1}, http=c, sleep=nosleep) and len(calls) == 2
    calls.clear()

    def denied(req):
        calls.append(1)
        return httpx.Response(401)
    async with httpx.AsyncClient(transport=httpx.MockTransport(denied)) as c:
        assert not await delivery.deliver({"issue": 1}, http=c, sleep=nosleep) and len(calls) == 1


async def test_delivery_skipped_when_unpaired():
    def boom(req):
        raise AssertionError("no network when unpaired")
    set_secret("SUPABASE_URL", "https://x.supabase.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as c:
        assert not await delivery.deliver({"issue": 1}, http=c)


async def test_build_now_stores_publishes_and_sends_link(db, bus, monkeypatch):
    paired()
    events = []

    async def on(ev):
        events.append(ev)
    bus.subscribe("brief.ready", on)
    sent = []

    class FakeLink:
        async def send(self, t, d):
            sent.append((t, d))
            return True
    import core.link.service as ls
    monkeypatch.setattr(ls, "get_service", lambda: FakeLink())
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(204))) as c:
        svc = service.BriefService(db, bus, http=c, clock=lambda: datetime(2026, 12, 4, 1, 30, tzinfo=TZ))
        monkeypatch.setattr(svc, "context", lambda: Context(connectors={}, world_fn=_none, issue_for=lambda n: store.issue_for(db, n)))
        b = await svc.build_now()
    await asyncio.sleep(0.05)
    assert b["issue"] == 1 and store.latest(db)["issue"] == 1
    assert events == [{"issue": 1}] and sent == [("brief.ready", {"issue": 1})]


async def _none(now, interests):
    return []


NID = "0123456789abcdef0123456789abcdef"


async def test_brief_check_updates_notion_and_audits(db):
    store.save(db, brief(1, datetime(2026, 12, 4, 1, 30, tzinfo=TZ),
                         [{"id": f"notion:{NID}", "kind": "task", "label": "x", "done": False}]))
    calls = []

    async def fake(pid, done):
        calls.append((pid, done))
        return {"ok": True}
    r = await checks.handle_check(db, {"item_id": f"notion:{NID}", "done": True}, set_done=fake)
    assert r["ok"] and calls == [(NID, True)]
    assert store.latest(db)["checklist"][0]["done"] is True
    row = db.audit_rows(1)[0]
    assert row["tool"] == "brief.check" and row["outcome"] == "ok" and row["caller"] == "phone"


async def test_brief_check_refusals_and_errors(db):
    store.save(db, brief(1, datetime(2026, 12, 4, 1, 30, tzinfo=TZ),
                         [{"id": f"notion:{NID}", "kind": "task", "label": "x", "done": False}]))

    async def fail(pid, done):
        return {"ok": False, "error": "HTTP 500"}

    async def never(pid, done):
        raise AssertionError("must not write")
    other = "f" * 32
    assert not (await checks.handle_check(db, {"item_id": f"notion:{other}", "done": True}, set_done=never))["ok"]
    assert not (await checks.handle_check(db, {"item_id": "gmail:1", "done": True}, set_done=never))["ok"]
    assert not (await checks.handle_check(db, {"item_id": f"notion:{NID}", "done": "yes"}, set_done=never))["ok"]
    assert not (await checks.handle_check(db, {"item_id": f"notion:{NID}", "done": False}, set_done=fail))["ok"]
    outcomes = [r["outcome"] for r in db.audit_rows(10)]
    assert outcomes[0] == "error" and "refused_unknown_item" in outcomes and len(outcomes) == 4
    assert store.latest(db)["checklist"][0]["done"] is False


async def test_link_hook_routes_brief_check(db, bus, monkeypatch):
    import core.link.service as ls
    svc = service.BriefService(db, bus)
    got, other = [], []

    async def on_check(data):
        got.append(data)
        return {"ok": True}
    monkeypatch.setattr(svc, "on_check", on_check)
    link = ls.get_service()
    orig = link.handle

    async def passthrough(msg):
        other.append(msg.type)
    link.handle = passthrough
    try:
        svc._hook_link()
        await link.handle(crypto.Message("brief.check", {"item_id": "notion:x", "done": True}, 0, "1"))
        await link.handle(crypto.Message("status", {}, 0, "2"))
        assert got == [{"item_id": "notion:x", "done": True}] and other == ["status"]
        svc._unhook_link()
        assert link.handle is passthrough
    finally:
        link.handle = orig


async def test_tool_and_routes(db, bus, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.briefing.api import router
    from core.tools.registry import REGISTRY, Tier
    assert REGISTRY["brief_rebuild"].tier is Tier.SAFE
    svc = service.attach(db, bus)
    started = []
    monkeypatch.setattr(svc, "rebuild_in_background", lambda: started.append(1) or True)
    assert (await REGISTRY["brief_rebuild"].fn())["ok"]
    app = FastAPI(); app.include_router(router)
    c = TestClient(app)
    assert c.get("/brief/latest").status_code == 404
    store.save(db, brief(4, datetime(2026, 12, 4, 1, 30, tzinfo=TZ)))
    assert c.get("/brief/latest").json()["issue"] == 4
    assert c.post("/brief/rebuild").json()["ok"] is True and len(started) == 2
    service._service = None


def test_routes_are_token_protected_in_app(db, bus):
    from fastapi.testclient import TestClient
    from core.app.server import create_app
    app = create_app("t" * 64, db=db, bus=bus, load_plugins=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/brief/latest").status_code == 401
        assert c.post("/brief/rebuild").status_code == 401
        assert c.get("/brief/latest", headers={"X-Jarvis-Token": "t" * 64}).status_code == 404
    service._service = None


async def test_hud_tick_uses_same_handler_and_audits_as_hud(db, bus, monkeypatch):
    store.save(db, brief(1, datetime(2026, 12, 4, 1, 30, tzinfo=TZ),
                         [{"id": f"notion:{NID}", "kind": "task", "label": "x", "done": False}]))
    calls = []

    async def fake(pid, done):
        calls.append((pid, done))
        return {"ok": True}
    monkeypatch.setattr(checks, "_notion_set_done", fake)
    svc = service.BriefService(db, bus)
    svc.start()
    try:
        await bus.publish("ui.event", {"panel_id": "brief", "action": "check", "payload": {"item_id": f"notion:{NID}", "done": True}})
        await bus.publish("ui.event", {"panel_id": "other", "action": "check", "payload": {"item_id": f"notion:{NID}", "done": False}})
        await asyncio.sleep(0.05)
    finally:
        await svc.stop()
    assert calls == [(NID, True)]
    assert db.audit_rows(1)[0]["caller"] == "hud"
