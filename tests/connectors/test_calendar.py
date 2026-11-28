import httpx, respx
from datetime import timedelta
from tests.connectors.conftest import set_s
from core.connectors import _util as U
from core.connectors.calendar import calendar, calendar_upcoming, calendar_free_slots, calendar_focus_blocks_now

def ics():
    n = U.now()
    s = n - timedelta(minutes=10)
    f = lambda d: d.astimezone(U.TZ).strftime("%Y%m%dT%H%M%S")
    t = (n + timedelta(days=1)).replace(hour=9, minute=0)
    return f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//t//
BEGIN:VEVENT
UID:1
DTSTAMP:20260101T000000Z
DTSTART;TZID=Asia/Jerusalem:{f(s)}
DTEND;TZID=Asia/Jerusalem:{f(s + timedelta(hours=1))}
SUMMARY:Deep Study לימוד
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTAMP:20260101T000000Z
DTSTART;TZID=Asia/Jerusalem:{f(t)}
DTEND;TZID=Asia/Jerusalem:{f(t + timedelta(hours=2))}
RRULE:FREQ=DAILY;COUNT=3
SUMMARY:Lecture
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTAMP:20260101T000000Z
DTSTART;VALUE=DATE:{(n + timedelta(days=2)).strftime('%Y%m%d')}
SUMMARY:Holiday
END:VEVENT
END:VCALENDAR""".replace("\n", "\r\n")

@respx.mock
async def test_calendar_multi(monkeypatch):
    set_s(monkeypatch, "GOOGLE_CALENDAR_ICS_URL", "webcal://a.test/1.ics, https://b.test/2.ics")
    respx.get("https://a.test/1.ics").mock(return_value=httpx.Response(200, text=ics()))
    respx.get("https://b.test/2.ics").mock(return_value=httpx.Response(200, text=ics()))
    snap = await calendar.snapshot()
    titles = [e["title"] for e in snap["next_7_days"]]
    assert "Deep Study לימוד" in titles and titles.count("Lecture") >= 3 and "Holiday" in titles
    r = await calendar_focus_blocks_now()
    assert r["ok"] and r["active"]
    f = await calendar_free_slots(min_minutes=15)
    assert f["ok"] and all(s["minutes"] >= 15 for s in f["slots"])
    assert (await calendar_upcoming(days=2))["ok"]
    assert (await calendar.health())[0]

@respx.mock
async def test_calendar_failure(monkeypatch):
    assert not (await calendar.health())[0]
    set_s(monkeypatch, "GOOGLE_CALENDAR_ICS_URL", "https://x.test/c.ics")
    respx.get("https://x.test/c.ics").mock(return_value=httpx.Response(404))
    ok, err = await calendar.health()
    assert not ok and "404" in err
    assert "error" in await calendar.snapshot()
    assert not (await calendar_upcoming())["ok"]
