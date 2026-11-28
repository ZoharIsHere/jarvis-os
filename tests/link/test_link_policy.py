from datetime import date, datetime, timedelta
from core.link import policy as P

SUN, FRI = date(2026, 11, 29), date(2026, 11, 27)


def ev(day, hhmm, title="x"):
    h, m = map(int, hhmm.split(":"))
    return {"start": datetime(day.year, day.month, day.day, h, m), "title": title}


def test_wake_from_first_event_minus_buffer():
    t, _ = P.compute_wake_time(SUN, [ev(SUN, "09:00"), ev(SUN, "08:00", "lesson")])
    assert t == datetime(2026, 11, 29, 6, 45)


def test_wake_capped_at_latest_on_workday():
    t, _ = P.compute_wake_time(SUN, [ev(SUN, "11:00")])
    assert t == datetime(2026, 11, 29, 8, 30)


def test_workday_without_events_defaults_latest():
    t, _ = P.compute_wake_time(SUN, [])
    assert t == datetime(2026, 11, 29, 8, 30)


def test_weekend_no_events_no_alarm_and_no_cap():
    assert P.compute_wake_time(FRI, []) is None
    t, _ = P.compute_wake_time(FRI, [ev(FRI, "12:00")])
    assert t == datetime(2026, 11, 27, 10, 45)


def test_earliest_floor():
    t, _ = P.compute_wake_time(SUN, [ev(SUN, "05:00")], buffer_min=60)
    assert t == datetime(2026, 11, 29, 4, 30)


def test_extract_events_tolerant():
    snap = {"events": [{"title": "Math", "start": "2026-11-29T08:00:00"}, {"title": "Holiday", "start": "2026-11-29", "all_day": True}],
            "timetable": [{"date": "2026-11-29", "time": "08:15", "subject": "Physics"}], "junk": 5}
    assert [x["title"] for x in P.extract_events(snap)] == ["Math", "Physics"]
    assert P.extract_events(None) == []


def test_extract_events_real_connector_shapes():
    """Shapes produced by core.connectors.calendar.snapshot() and mashov.snapshot()."""
    cal = {"now": "2026-11-28T20:00+02:00", "next_7_days": [
        {"title": "Lecture", "start": "2026-11-29T08:30:00+02:00", "end": "2026-11-29T10:00:00+02:00",
         "all_day": False, "location": None},
        {"title": "Holiday", "start": "2026-11-29T00:00:00+02:00", "end": "2026-11-30T00:00:00+02:00",
         "all_day": True, "location": None}]}
    mashov = {"timetable_today": [{"lesson": 1, "start": "2026-11-29T08:00+02:00", "subject": "Math",
                                   "teacher": "T", "room": "5"}],
              "grades": [{"subject": "Math", "grade": 95.0, "type": "test", "date": "2026-11-20", "scale": "0-100"}],
              "homework": [{"date": "2026-11-29", "subject": "Math", "text": "ex 5"}], "behaviour": []}
    assert [e["title"] for e in P.extract_events(cal)] == ["Lecture"]
    assert [e["title"] for e in P.extract_events(mashov)] == ["Math"]


def test_next_plan_time():
    assert P.next_plan_time(datetime(2026, 11, 28, 20, 0)) == datetime(2026, 11, 28, 21, 0)
    assert P.next_plan_time(datetime(2026, 11, 28, 21, 0)) == datetime(2026, 11, 29, 21, 0)


def test_event_reminders():
    now = datetime(2026, 11, 29, 9, 0)
    evs = [ev(SUN, "09:08", "a"), ev(SUN, "09:30", "b"), ev(SUN, "08:55", "past")]
    due = P.due_event_reminders(now, evs, set())
    assert [d["title"] for d in due] == ["a"] and due[0]["minutes"] == 8
    assert P.due_event_reminders(now, evs, {due[0]["key"]}) == []


def test_rewake_escalation_max_three():
    w = P.WakeTracker()
    t0 = datetime(2026, 11, 29, 7, 0)
    w.dismissed(t0)
    assert w.tick(t0 + timedelta(minutes=9), None) is None
    assert w.tick(t0 + timedelta(minutes=10), None)["level"] == 1
    assert w.tick(t0 + timedelta(minutes=15), None) is None
    assert w.tick(t0 + timedelta(minutes=20), None)["level"] == 2
    assert w.tick(t0 + timedelta(minutes=30), None)["level"] == 3
    assert w.tick(t0 + timedelta(minutes=40), None) is None


def test_rewake_cancelled_by_unlock():
    w = P.WakeTracker()
    t0 = datetime(2026, 11, 29, 7, 0)
    w.dismissed(t0)
    assert w.tick(t0 + timedelta(minutes=12), t0 + timedelta(minutes=3)) is None
    assert w.armed is False


def test_focus_nudge_then_violation():
    f = P.FocusTracker()
    t = datetime(2026, 11, 29, 10, 0)
    kw = dict(focus_active=True, screen_on=True, foreground="com.instagram.android")
    assert f.update(t, **kw) == []
    assert f.update(t + timedelta(seconds=179), **kw) == []
    assert [x["action"] for x in f.update(t + timedelta(seconds=181), **kw)] == ["focus.nudge"]
    assert f.update(t + timedelta(seconds=300), **kw) == []
    assert [x["action"] for x in f.update(t + timedelta(seconds=365), **kw)] == ["focus.violation"]


def test_focus_resets():
    f = P.FocusTracker()
    t = datetime(2026, 11, 29, 10, 0)
    f.update(t, focus_active=True, screen_on=True, foreground="com.snapchat.android")
    assert f.update(t + timedelta(minutes=5), focus_active=False, screen_on=True, foreground="com.snapchat.android") == []
    assert f.since is None
    assert f.update(t + timedelta(minutes=6), focus_active=True, screen_on=True, foreground="com.android.chrome") == []


def test_active_focus_block():
    now = datetime(2026, 11, 29, 10, 0)
    assert P.active_focus_block(now, [{"start": "2026-11-29T09:00:00", "end": "2026-11-29T11:00:00"}])
    assert not P.active_focus_block(now, [{"start": "2026-11-29T11:00:00", "end": "2026-11-29T12:00:00"}])
