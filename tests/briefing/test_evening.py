"""Evening build + creds.sync (docs/BRIEF.md 5.1, 5.2)."""
import asyncio
import hashlib
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.briefing import compiler, creds, schema, service
from core.briefing.compiler import Context
from core.connectors import _util as U
from core.security.secrets import set_secret

TZ = ZoneInfo("Asia/Jerusalem")
EVENING = datetime(2026, 12, 4, 19, 45, 3, tzinfo=TZ)     # Friday
MORNING = datetime(2026, 12, 5, 8, 0, tzinfo=TZ)
SECRET_VALUES = ("hunter2-app-pass", "tok-oauth1-secret", "tok-oauth2-secret", "https://calendar.google.test/private/abc123/basic.ics")


class Fake:
    def __init__(self, snap):
        self.id, self.snap = "x", snap

    async def snapshot(self):
        return self.snap


SNAPS = {
    "calendar": {"today": [{"title": "אירוע של הערב", "start": "21:00", "end": "22:00"}],
                 "next_7_days": [
                     {"title": "ריצה, 5 ק\"מ", "start": "2026-12-05T09:30:00+02:00", "end": "2026-12-05T10:15:00+02:00"},
                     {"title": "אירוע של הערב", "start": "2026-12-04T21:00:00+02:00", "end": "2026-12-04T22:00:00+02:00"}]},
    "garmin": {"sleep": {"score": 78, "hours": 6.87, "minutes": 412, "start": "00:20", "end": "07:12"},
               "body_battery": {"now": 74}},
    "weather": {"now": {"temp_c": 13.2, "sky_he": "בהיר"},
                "days": [{"date": "2026-12-04", "max_c": 21.4, "sunrise": "06:24", "sunset": "16:37"},
                         {"date": "2026-12-05", "max_c": 19.0, "sky_he": "מעונן", "sunrise": "06:25", "sunset": "16:37"}]},
    "lemida": {"courses": [], "grades": [], "replies": [],
               "deadlines": [{"name": "תרגיל 4", "course": "מבוא", "due": "2026-12-06T23:59:00+02:00"}]},
}


def ctx(snaps=None, llm=None, resolver=None, state=None):
    state = state if state is not None else {}
    conns = {cid: Fake(s) for cid, s in (SNAPS if snaps is None else snaps).items()}

    async def world(now, interests):
        return []
    return Context(connectors=conns, world_fn=world, llm=llm, state_get=state.get, state_put=state.__setitem__,
                   realit_resolver=resolver, issue_for=lambda n: 3)


# ---------------------------------------------------------------- targeting and for_date
@pytest.mark.parametrize("now,want", [
    (datetime(2026, 12, 4, 14, 59, tzinfo=TZ), "2026-12-04"),
    (datetime(2026, 12, 4, 15, 0, tzinfo=TZ), "2026-12-05"),
    (EVENING, "2026-12-05"),
    (datetime(2026, 12, 4, 6, 0, tzinfo=TZ), "2026-12-04"),
])
async def test_for_date_targeting(now, want):
    b = await compiler.build_brief(now, ctx=ctx())
    assert b["for_date"] == want and b["generated_at"] == now.isoformat(timespec="seconds")
    assert b["refreshed_at"] is None and b["refresh_status"] == {}


async def test_evening_build_computed_against_next_morning():
    b = await compiler.build_brief(EVENING, ctx=ctx())
    assert [t["title"] for t in b["today"]] == ["ריצה, 5 ק\"מ"]          # tonight's event is not part of tomorrow
    assert b["today"][0]["detail"] == "19°, מעונן"                       # the day's high, not the build-time reading
    assert b["dial"]["daylight"] == {"sunrise": "06:25", "sunset": "16:37"}   # for_date's sun, not today's
    assert b["lead"]["why"].startswith("המועד מחר")                      # due Dec 6 23:59, read on Dec 5
    assert b["lead"]["due_label"] == "DUE SUN 23:59"
    assert b["next_issue_label"] == "06.12 · 06:30"


async def test_morning_build_same_day_uses_today_view():
    b = await compiler.build_brief(MORNING, ctx=ctx())
    assert b["for_date"] == "2026-12-05" and b["lead"]["why"].startswith("המועד מחר")


async def test_same_day_build_before_15_keeps_calendar_today():
    b = await compiler.build_brief(datetime(2026, 12, 4, 9, 0, tzinfo=TZ), ctx=ctx())
    assert [t["title"] for t in b["today"]] == ["אירוע של הערב"]
    assert b["lead"]["why"].startswith("המועד בעוד 2 ימים")


async def test_issue_is_keyed_on_for_date(db):
    from core.briefing import store
    b1 = await compiler.build_brief(EVENING, ctx=ctx())
    store.save(db, {**b1, "issue": 5})
    assert store.issue_for(db, compiler.reference_time(datetime(2026, 12, 5).date())) == 5   # 20:45 rebuild / morning start
    assert store.issue_for(db, compiler.reference_time(datetime(2026, 12, 6).date())) == 6


# ---------------------------------------------------------------- opening
BAD = ("ישנת", "שינה", "מעלות", "בהיר", "מעונן", "°")


async def test_opening_has_no_sleep_or_weather():
    b = await compiler.build_brief(EVENING, ctx=ctx())
    assert b["opening"].startswith("בוקר טוב") and not any(w in b["opening"] for w in BAD)
    assert b["body"]["sleep_minutes"] == 412 and b["body"]["weather"]["max_c"] == 19   # data stays for the phone to overwrite
    assert compiler.sleep_weather_sentences("זהר", b["body"], b["body"]["weather"])[0].startswith("ישנת 6 שעות ו-52 דקות")


async def test_opening_llm_prompt_and_output_guarded():
    seen = {}

    async def wet(msgs):
        seen["p"] = msgs[1]["content"]
        seen["sys"] = msgs[0]["content"]
        return "בוקר טוב, זהר. ישנת שבע שעות וזה מצוין למדי. בחוץ 13 מעלות והיום רגוע."
    b = await compiler.build_brief(EVENING, ctx=ctx(llm=wet))
    assert not any(w in b["opening"] for w in BAD)                         # fell back to the template
    assert "sleep_minutes" not in seen["p"] and "weather" not in seen["p"] and "°" not in seen["p"]
    assert "Do NOT mention sleep" in seen["sys"]

    async def fine(msgs):
        return "בוקר טוב, זהר. התרגיל ביום ראשון הוא הדבר המרכזי. ביומן ריצה אחת בבוקר."
    b = await compiler.build_brief(EVENING, ctx=ctx(llm=fine))
    assert b["opening"].startswith("בוקר טוב, זהר. התרגיל")


# ---------------------------------------------------------------- refresh block
HTML = '<select name="cls"><option value="27">יב - 3</option><option value="28">יב - 4</option></select>'


def setup_connectors(tmp_path):
    set_secret("REALIT_CLASS", "יב - 4")
    set_secret("REALIT_SKIP", "מתמטיקה, משני")
    set_secret("REALIT_TEACHERS", "פיזיקה:תבל רמי")
    set_secret("GOOGLE_CALENDAR_ICS_URL", "webcal://calendar.google.test/private/abc123/basic.ics, https://b.test/x.ics")
    set_secret("GMAIL_ADDRESS", "z@example.test")
    set_secret("GMAIL_APP_PASSWORD", SECRET_VALUES[0])
    g = U.data_dir("garmin")
    (g / "oauth1_token.json").write_text(json.dumps({"oauth_token": SECRET_VALUES[1]}))
    (g / "oauth2_token.json").write_text(json.dumps({"access_token": SECRET_VALUES[2]}))


async def test_refresh_block_contents(tmp_path):
    setup_connectors(tmp_path)
    calls, state = [], {}

    async def resolver(label):
        calls.append(label)
        from core.connectors import realit
        return realit.class_options(HTML).get(label)
    b = await compiler.build_brief(EVENING, ctx=ctx(resolver=resolver, state=state))
    assert b["refresh"] == {
        "realit": {"base": "https://realit.shahaf.site/", "cls": "28", "skip": ["מתמטיקה", "משני"], "teachers": {"פיזיקה": "תבל רמי"}},
        "weather": {"lat": 31.973, "lon": 34.7925, "tz": "Asia/Jerusalem"},
        "calendar": True, "gmail": True, "garmin": True}
    assert calls == ["יב-4"] and state["brief:realit_cls"]["cls"] == "28"
    await compiler.build_brief(EVENING, ctx=ctx(resolver=resolver, state=state))
    assert calls == ["יב-4"]                                               # cached, no second fetch
    blob = json.dumps(b, ensure_ascii=False)
    assert not any(v in blob for v in SECRET_VALUES)                        # no secrets inside the brief


async def test_refresh_without_resolution_or_connectors():
    set_secret("REALIT_CLASS", "יב-4")

    async def boom(label):
        raise RuntimeError("site down")
    b = await compiler.build_brief(EVENING, ctx=ctx(resolver=boom))
    assert "realit" not in b["refresh"]
    assert b["refresh"]["calendar"] is False and b["refresh"]["gmail"] is False and b["refresh"]["garmin"] is False
    assert b["refresh"]["weather"]["tz"] == "Asia/Jerusalem"
    assert schema.validate_brief(b)["refresh"] == b["refresh"]


def test_schema_refresh_fields_default():
    out = schema.validate_brief({"issue": 1, "generated_at": "2026-12-04T19:45:00+02:00", "opening": "שלום עולם"})
    assert out["for_date"] is None and out["refreshed_at"] is None and out["refresh_status"] == {} and out["refresh"] is None


# ---------------------------------------------------------------- creds.sync
class FakeLink:
    def __init__(self):
        self.sent = []
        self.ok = True
        self.transport = type("T", (), {"connected": asyncio.Event()})()

    async def send(self, t, d):
        self.sent.append((t, d))
        return self.ok


@pytest.fixture
def link(monkeypatch):
    import core.link.service as ls
    fl = FakeLink()
    monkeypatch.setattr(ls, "get_service", lambda: fl)
    return fl


def test_payload_hash_rule_and_sections(tmp_path):
    assert creds.build_payload() is None                                    # nothing configured
    set_secret("GMAIL_ADDRESS", "z@example.test")
    assert creds.build_payload() is None                                    # needs both parts
    set_secret("GMAIL_APP_PASSWORD", "pw")
    p = creds.build_payload()
    assert set(p) == {"v", "gmail", "hash"} and p["gmail"] == {"address": "z@example.test", "app_password": "pw"}
    body = {k: v for k, v in p.items() if k != "hash"}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert p["hash"] == hashlib.sha256(canon).hexdigest()
    setup_connectors(tmp_path)
    full = creds.build_payload()
    assert full["v"] == 1 and set(full) == {"v", "garmin", "gmail", "calendar", "hash"}
    assert full["calendar"]["ics"] == ["https://calendar.google.test/private/abc123/basic.ics", "https://b.test/x.ics"]
    assert set(full["garmin"]) == {"oauth1", "oauth2"} and full["hash"] != p["hash"]
    (U.data_dir("garmin") / "oauth2_token.json").unlink()
    assert "garmin" not in creds.build_payload()                            # incomplete tokens are omitted


async def test_creds_sync_ack_and_resend(db, bus, link, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    setup_connectors(tmp_path)
    svc = service.BriefService(db, bus, clock=lambda: EVENING)
    assert await svc.sync_creds("build")
    t, msg = link.sent[0]
    assert t == "creds.sync" and msg["hash"] == creds.payload_hash(msg)
    row = db.audit_rows(1)[0]
    assert row["tool"] == "creds.sync" and row["outcome"] == "sent"
    assert json.loads(row["args"]) == {"sections": ["garmin", "gmail", "calendar"]}
    assert await svc.sync_creds("link-connect") and len(link.sent) == 2    # no ack yet: resent on the next trigger
    assert not svc.on_creds_ack({"hash": "nope"}) and not svc.on_creds_ack(None)
    assert svc.on_creds_ack({"hash": msg["hash"]}) and svc.acked_hash() == msg["hash"]
    assert not await svc.sync_creds("build") and len(link.sent) == 2         # acked: quiet
    set_secret("GMAIL_APP_PASSWORD", "changed")                              # new hash: sent again
    assert await svc.sync_creds("build") and link.sent[-1][1]["hash"] != msg["hash"]
    everything = caplog.text + json.dumps(db.audit_rows(50), ensure_ascii=False)
    assert not any(v in everything for v in SECRET_VALUES + ("changed",))


async def test_creds_not_audited_when_link_offline(db, bus, link, tmp_path):
    setup_connectors(tmp_path)
    link.ok = False
    svc = service.BriefService(db, bus)
    assert not await svc.sync_creds()
    assert db.audit_rows(5) == []


async def test_creds_sent_after_build_and_on_link_connect(db, bus, link, tmp_path, monkeypatch):
    setup_connectors(tmp_path)
    svc = service.BriefService(db, bus, clock=lambda: EVENING)
    monkeypatch.setattr(svc, "context", lambda: ctx(state={}))
    await svc.build_now(deliver=False)
    assert [t for t, _ in link.sent] == ["creds.sync"]
    await svc.link_tick()                                                    # relay down: no edge
    assert len(link.sent) == 1
    link.transport.connected.set()
    await svc.link_tick()
    assert len(link.sent) == 2
    await svc.link_tick()                                                    # still up: no extra send
    assert len(link.sent) == 2
    link.transport.connected.clear()
    await svc.link_tick()
    link.transport.connected.set()
    await svc.link_tick()
    assert len(link.sent) == 3


async def test_link_hook_routes_creds_ack(db, bus, monkeypatch):
    import core.link.service as ls
    from core.link import crypto
    svc = service.BriefService(db, bus)
    link = ls.get_service()
    orig = link.handle
    other = []

    async def passthrough(msg):
        other.append(msg.type)
    link.handle = passthrough
    try:
        svc._hook_link()
        h = "ab" * 32
        await link.handle(crypto.Message("creds.ack", {"hash": h}, 0, "1"))
        assert svc.acked_hash() == h and other == []
        svc._unhook_link()
    finally:
        link.handle = orig


def _jwt(exp: float) -> str:
    import base64, json as _j
    b = lambda o: base64.urlsafe_b64encode(_j.dumps(o).encode()).decode().rstrip("=")  # noqa: E731
    return f"{b({'alg': 'none'})}.{b({'exp': exp, 'client_id': 'c'})}.sig"


def test_garmin_di_sends_access_token_only(monkeypatch, tmp_path):
    import json as _j
    from core.briefing import creds
    from core.connectors import _util as U
    d = U.data_dir("garmin")
    now = 1_800_000_000.0
    (d / "garmin_tokens.json").write_text(_j.dumps({"di_token": _jwt(now + 20 * 3600), "di_refresh_token": "REFRESH-SECRET-XYZ",
                                                     "di_client_id": "c"}))
    g = creds._garmin(now)
    assert g == {"di_token": _jwt(now + 20 * 3600), "exp": int(now + 20 * 3600)} and "REFRESH-SECRET-XYZ" not in _j.dumps(g)


def test_garmin_di_refreshes_when_short(monkeypatch):
    import json as _j
    from core.briefing import creds
    from core.connectors import _util as U
    d = U.data_dir("garmin")
    now = 1_800_000_000.0
    (d / "garmin_tokens.json").write_text(_j.dumps({"di_token": _jwt(now + 3600), "di_refresh_token": "R"}))

    def fake_refresh(tokdir):
        (tokdir / "garmin_tokens.json").write_text(_j.dumps({"di_token": _jwt(now + 29 * 3600), "di_refresh_token": "R2"}))
    monkeypatch.setattr(creds, "_refresh_di", fake_refresh)
    assert creds._garmin(now)["exp"] == int(now + 29 * 3600)
    monkeypatch.setattr(creds, "_refresh_di", lambda tokdir: (_ for _ in ()).throw(RuntimeError("x")))
    (d / "garmin_tokens.json").write_text(_j.dumps({"di_token": _jwt(now - 10)}))
    assert creds._garmin(now) is None  # expired and refresh failed: send nothing rather than a dead token
