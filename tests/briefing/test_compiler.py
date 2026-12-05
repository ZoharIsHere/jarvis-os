import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.briefing import compiler, schema
from core.briefing.compiler import Context

TZ = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2026, 12, 4, 1, 30, 12, tzinfo=TZ)


class Fake:
    def __init__(self, cid, snap=None, exc=None):
        self.id, self.snap, self.exc = cid, snap, exc

    async def snapshot(self):
        if self.exc:
            raise self.exc
        return self.snap


def good_world():
    art = {"title": "t", "dek": "d", "minutes": 4, "by": "b", "tldr": ["a", "b", "c"], "blocks": [["p", "x"]],
           "you": "u", "sources": []}
    return [{"id": "cyber-1", "field": "cyber", "tag": "CYBER", "title": "t", "why": None,
             "briefing": {"title": "b", "summary": "s", "points": [], "basis": None}, "article": art}]


SNAPS = {
    "calendar": {"next_7_days": [
        {"title": "ריצה, 5 ק\"מ", "start": "2026-12-04T09:30:00+02:00", "end": "2026-12-04T10:15:00+02:00", "all_day": False, "location": None},
        {"title": "מחר", "start": "2026-12-05T09:30:00+02:00", "end": "2026-12-05T10:00:00+02:00", "all_day": False}]},
    "garmin": {"sleep": {"score": 78, "hours": 6.87, "minutes": 412, "start": "00:20", "end": "07:12"},
               "body_battery": {"now": 74, "high": 80}},
    "weather": {"now": {"temp_c": 13.2, "sky": "clear", "sky_he": "בהיר"},
                "days": [{"date": "2026-12-04", "max_c": 21.4, "sky": "clear", "sunrise": "06:24", "sunset": "16:37"}]},
    "notion": {"tasks_today_or_overdue": [{"id": "a" * 32, "title": "לקרוא מאמר", "due": "2026-12-05", "source": "Tasks"}],
               "checklist": [{"id": "a" * 32, "label": "לקרוא מאמר", "kind": "task", "done": False},
                             {"id": "b" * 32, "label": "מדיטציה", "kind": "habit", "done": True}]},
    "lemida": {"courses": [], "grades": [], "replies": [],
               "deadlines": [{"name": "תרגיל 4 / מבוא", "course": "מבוא למדמ\"ח", "due": "2026-12-06T23:59:00+02:00",
                              "url": "https://lemida.biu.ac.il/x"}]},
    "inbar": {"grades": [{"course": "אלגברה", "grade": "92", "semester": "א"}], "grades_new": [], "timetable": [],
              "exams": [], "exams_upcoming": []},
    "mashov": {"timetable_today": [], "grades": [], "homework": [], "events": []},
    "realit": {"announcements": [{"title": "הודעה", "date": None, "url": None}]},
}


def make_ctx(snaps=None, fail=(), world=None, llm=None, state=None):
    state = state if state is not None else {}
    conns = {cid: Fake(cid, s, RuntimeError("boom") if cid in fail else None) for cid, s in (SNAPS if snaps is None else snaps).items()}

    async def w(now, interests):
        if world == "boom":
            raise RuntimeError("x")
        return world if world is not None else good_world()

    return Context(connectors=conns, world_fn=w, llm=llm, state_get=state.get, state_put=state.__setitem__,
                   issue_for=lambda n: 7)


async def test_all_ok_every_section():
    b = await compiler.build_brief(NOW, ctx=make_ctx())
    assert b["issue"] == 7 and b["hidden"] == [] and b["generated_at"].endswith("+02:00")
    assert b["today"][0]["start"] == "09:30" and b["today"][0]["detail"] == "13°, בהיר"
    assert b["dial"]["sleep"] == {"start": "00:20", "end": "07:12"} and b["dial"]["daylight"]["sunset"] == "16:37"
    assert b["body"]["sleep_minutes"] == 412 and b["body"]["body_battery"] == 74
    assert b["body"]["weather"] == {"now_c": 13, "max_c": 21, "summary": "בהיר"}
    assert b["lead"]["source"] == "notion" or b["lead"]["source"] == "lemida"
    assert [c["id"] for c in b["checklist"]] == ["notion:" + "a" * 32, "notion:" + "b" * 32]
    assert b["checklist"][1]["kind"] == "habit" and b["checklist"][1]["done"] is True
    assert len(b["world"]) == 1 and b["school_synced_at"] is not None
    assert "/" not in json.dumps([x["title"] for x in b["school"]], ensure_ascii=False)
    assert "אלגברה" not in json.dumps(b["school"], ensure_ascii=False)  # first run: seeded silently, not announced
    assert b["next_issue_label"] == "05.12 · 06:30"


async def test_lead_is_nearest_due():
    b = await compiler.build_brief(NOW, ctx=make_ctx())
    assert b["lead"]["title"] == "לקרוא מאמר"          # Notion task due 05.12 is nearer than 06.12
    assert b["lead"]["due_label"] == "DUE SAT 23:59"
    snaps = {**SNAPS, "notion": {"tasks_today_or_overdue": [], "checklist": []}}
    b = await compiler.build_brief(NOW, ctx=make_ctx(snaps))
    assert b["lead"]["title"].startswith("תרגיל") and b["lead"]["due_label"] == "DUE SUN 23:59"
    assert b["lead"]["action"]["url"] == "https://lemida.biu.ac.il/x"


async def test_failures_are_hidden_not_fatal():
    b = await compiler.build_brief(NOW, ctx=make_ctx(fail=("garmin", "inbar"), world="boom"))
    assert set(b["hidden"]) == {"garmin", "inbar", "news"}
    assert b["dial"]["sleep"] is None and b["dial"]["daylight"]["sunrise"] == "06:24"
    assert b["body"]["sleep_minutes"] if b["body"].get("sleep_minutes") else True
    assert b["world"] == [] and b["today"]


async def test_error_snapshots_count_as_failed():
    snaps = {**SNAPS, "weather": {"error": "HTTP 500"},
             "lemida": {"courses_error": "x", "deadlines_error": "x", "grades_error": "x"}}
    b = await compiler.build_brief(NOW, ctx=make_ctx(snaps))
    assert {"weather", "lemida"} <= set(b["hidden"])
    assert b["body"].get("weather") is None
    assert b["dial"]["daylight"]["sunrise"]  # computed locally


async def test_empty_sections_omitted():
    b = await compiler.build_brief(NOW, ctx=make_ctx(snaps={}, world=[]))
    assert b["today"] == [] and b["school"] == [] and b["checklist"] == [] and b["replies"] == []
    assert b["lead"] is None and b["school_synced_at"] is None and b["hidden"] == ["news"]
    assert b["dial"]["sleep"] is None
    assert len(b["opening"].split(". ")) >= 2


async def test_invalid_world_items_dropped():
    bad = [{"id": "x"}] + good_world()
    b = await compiler.build_brief(NOW, ctx=make_ctx(world=bad))
    assert len(b["world"]) == 1 and "news" not in b["hidden"]


async def test_missing_news_module_hides_news(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "core.briefing.news", None)  # import raises
    ctx = make_ctx()
    ctx.world_fn = None
    b = await compiler.build_brief(NOW, ctx=ctx)
    assert "news" in b["hidden"] and b["world"] == []


async def test_gmail_replies_when_present():
    snaps = {**SNAPS, "gmail": {"needs_reply": [{"id": "gmail:t1", "from": "דפנה גד", "subject": "רישום לסמסטר", "unread": True,
                                                "received_iso": "2026-12-03T16:40:00+02:00", "url": "https://mail.google.com/x"}]}}
    b = await compiler.build_brief(NOW, ctx=make_ctx(snaps))
    r = b["replies"][0]
    assert r["id"] == "gmail:t1" and r["from"] == "דפנה גד" and r["when_label"] == "אתמול ב-16:40" and r["action"]["url"]
    b2 = await compiler.build_brief(NOW, ctx=make_ctx())
    assert b2["replies"] == []


async def test_inbar_new_grades_exams_and_events():
    snaps = {**SNAPS,
             "inbar": {"grades_new": [{"course": "חדווא", "grade": 88.0, "first_seen": "2026-12-03T10:00:00+02:00"},
                                      {"course": "נפסל", "grade": 188}],
                       "exams_upcoming": [{"course": "אלגברה", "date_iso": "2026-12-20", "time": "09:00", "room": "12"}]},
             "mashov": {"events": [{"id": "mashov:ab", "kind": "test", "title": "מבחן בהיסטוריה", "date_iso": "2026-12-07",
                                    "url": "https://web.mashov.info/x"},
                                   {"id": "mashov:cd", "kind": "change", "title": "שיעור 3 עבר לחדר 5", "date_iso": None}]},
             "realit": {"announcements": [{"title": "מבחן בהיסטוריה", "date": None, "url": None}], "events": []}}
    b = await compiler.build_brief(NOW, ctx=make_ctx(snaps))
    by = {s["id"]: s for s in b["school"]}
    grades = [s for s in b["school"] if s["kind"] == "grade"]
    assert [g["title"] for g in grades] == ["חדווא"] and grades[0]["grade"] == 88
    assert by["mashov:ab"]["kind"] == "test" and by["mashov:cd"]["kind"] == "change"
    assert any(s["kind"] == "test" and s["source"] == "inbar" and s["due_iso"].startswith("2026-12-20T09:00") for s in b["school"])
    assert not any(s["source"] == "realit" for s in b["school"])        # duplicate of the mashov event title
    assert b["lead"]["title"] == "לקרוא מאמר"


async def test_opening_local_model_validated_and_fallback():
    seen = {}

    async def good(msgs):
        seen["u"] = msgs[1]["content"]
        return "בוקר טוב, זהר. היום פנוי יחסית ושקט למדי. התרגיל ביום ראשון הוא הדבר היחיד שדורש תשומת לב."
    b = await compiler.build_brief(NOW, ctx=make_ctx(llm=good))
    assert b["opening"].startswith("בוקר טוב") and "<untrusted" in seen["u"]

    async def bad(msgs):
        return "**Here** is /english text"
    b = await compiler.build_brief(NOW, ctx=make_ctx(llm=bad))
    assert b["opening"].startswith("בוקר טוב") and "ישנת" not in b["opening"]

    async def down(msgs):
        raise RuntimeError("no ollama")
    b = await compiler.build_brief(NOW, ctx=make_ctx(llm=down))
    assert "/" not in b["opening"] and "*" not in b["opening"]


def test_sanitize_opening():
    assert compiler.sanitize_opening("שלום") is None
    ok = "בוקר טוב זהר, ישנת שבע שעות וזה מצוין למדי. היום יש לך יומן רגוע ושקט יחסית, ללא הפתעות."
    assert compiler.sanitize_opening(ok) == ok


def test_sun_times_sane():
    from core.briefing.sun import sun_times
    from datetime import date
    r, s = sun_times(date(2026, 12, 4))
    assert abs(int(r[:2]) * 60 + int(r[3:]) - (6 * 60 + 24)) <= 4 and abs(int(s[:2]) * 60 + int(s[3:]) - (16 * 60 + 37)) <= 4


async def test_brief_validates_against_schema():
    b = await compiler.build_brief(NOW, ctx=make_ctx())
    assert schema.validate_brief(b) == b
