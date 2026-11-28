"""Wake-up, focus and reminder policy (CONTRACT section 7). Pure logic: no I/O, injectable clocks.

Snapshot shapes are not frozen by the contract, so extraction is deliberately tolerant:
look for lists of dicts under keys like events/lessons/timetable and read start/time fields.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

DEFAULT_WAKE_BUFFER_MIN = 75
DEFAULT_LATEST_WAKE = "08:30"
DEFAULT_EARLIEST_WAKE = "04:30"
# Israeli school/work week: Sunday..Thursday (python weekday(): Mon=0 .. Sun=6)
DEFAULT_WORKDAYS = (6, 0, 1, 2, 3)
EVENING_PLAN_HOUR = 21
REWAKE_AFTER_MIN = 10
MAX_REWAKES = 3
FOCUS_GRACE_S = 180
FOCUS_ESCALATE_S = 180
FOCUS_NUDGE_COOLDOWN_S = 300
EVENT_REMINDER_MIN = 10

DISTRACTING_APPS = frozenset({
    "com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.instagram.android",
    "com.google.android.youtube", "com.snapchat.android", "com.facebook.katana",
    "com.twitter.android", "com.reddit.frontpage", "com.facebook.orca",
})

_LIST_KEYS = ("events", "upcoming", "next_7_days", "timetable_today", "today", "tomorrow", "next", "items", "lessons", "timetable",
              "schedule", "classes", "days")
_START_KEYS = ("start", "start_iso", "start_time", "begin", "starts_at", "datetime", "at", "time")


def parse_hhmm(s: str) -> time:
    h, m = s.strip().split(":")[:2]
    return time(int(h), int(m))


def _parse_dt(v: Any, day_hint: date | None) -> datetime | None:
    if not isinstance(v, str):
        return None
    v = v.strip()
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        if "T" not in v and " " not in v:
            return None  # date only = all day
        return dt
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", v)
    if m and day_hint:
        return datetime.combine(day_hint, time(int(m.group(1)), int(m.group(2))))
    return None


def _walk(obj: Any, out: list[dict[str, Any]], depth: int = 0) -> None:
    if depth > 4:
        return
    if isinstance(obj, list):
        for it in obj:
            if isinstance(it, dict):
                out.append(it)
                _walk(it, out, depth + 1)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in _LIST_KEYS or depth == 0:
                _walk(v, out, depth + 1)


def extract_events(snapshot: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return [{"start": datetime, "title": str}] for timed items found in a connector snapshot."""
    if not snapshot:
        return []
    items: list[dict[str, Any]] = []
    _walk(snapshot, items)
    res = []
    for it in items:
        if it.get("all_day") or it.get("allDay"):
            continue
        day_hint = None
        d = it.get("date") or it.get("day")
        if isinstance(d, str):
            try:
                day_hint = date.fromisoformat(d[:10])
            except ValueError:
                pass
        start = None
        for k in _START_KEYS:
            start = _parse_dt(it.get(k), day_hint)
            if start:
                break
        if start:
            title = str(it.get("title") or it.get("summary") or it.get("subject") or it.get("name") or "event")
            res.append({"start": start, "title": title})
    return sorted(res, key=lambda e: e["start"])


def is_workday(d: date, workdays: Iterable[int] = DEFAULT_WORKDAYS) -> bool:
    return d.weekday() in tuple(workdays)


def compute_wake_time(day: date, events: list[dict[str, Any]], *, buffer_min: int = DEFAULT_WAKE_BUFFER_MIN,
                      latest_wake: str = DEFAULT_LATEST_WAKE, earliest_wake: str = DEFAULT_EARLIEST_WAKE,
                      workdays: Iterable[int] = DEFAULT_WORKDAYS) -> tuple[datetime, str] | None:
    """Morning wake time for `day`, or None (no alarm). Returns (time, reason)."""
    todays = [e for e in events if e["start"].date() == day]
    first = min((e["start"] for e in todays), default=None)
    floor = datetime.combine(day, parse_hhmm(earliest_wake))
    cap = datetime.combine(day, parse_hhmm(latest_wake))
    if first is not None:
        t = first - timedelta(minutes=buffer_min)
        reason = f"{first.strftime('%H:%M')} {todays[0]['title']}"
        if is_workday(day, workdays):
            t = min(t, cap)
        t = max(t, floor)
        return t, reason
    if is_workday(day, workdays):
        return cap, "default weekday wake"
    return None


def next_plan_time(now: datetime, hour: int = EVENING_PLAN_HOUR) -> datetime:
    t = datetime.combine(now.date(), time(hour, 0))
    return t if t > now else t + timedelta(days=1)


def due_event_reminders(now: datetime, events: list[dict[str, Any]], sent: set[str],
                        lead_min: int = EVENT_REMINDER_MIN) -> list[dict[str, Any]]:
    """Events starting within lead_min minutes (and not yet started) that have not been reminded."""
    out = []
    for e in events:
        key = f"{e['start'].isoformat()}|{e['title']}"
        if key in sent:
            continue
        delta = (e["start"] - now).total_seconds()
        if 0 < delta <= lead_min * 60:
            out.append({**e, "key": key, "minutes": max(1, round(delta / 60))})
    return out


@dataclass
class WakeTracker:
    """Re-wake escalation: no unlock within 10 min of dismissal -> wake.now (max 3)."""
    after_min: int = REWAKE_AFTER_MIN
    max_rewakes: int = MAX_REWAKES
    deadline: datetime | None = None
    dismissed_at: datetime | None = None
    count: int = 0
    armed: bool = False

    def dismissed(self, at: datetime) -> None:
        self.armed = True
        self.dismissed_at = at
        self.count = 0
        self.deadline = at + timedelta(minutes=self.after_min)

    def unlocked(self) -> None:
        self.armed = False
        self.deadline = None
        self.count = 0

    def tick(self, now: datetime, last_unlock: datetime | None) -> dict[str, Any] | None:
        if not self.armed or self.deadline is None:
            return None
        if last_unlock is not None and self.dismissed_at is not None and last_unlock >= self.dismissed_at:
            self.unlocked()
            return None
        if now < self.deadline:
            return None
        if self.count >= self.max_rewakes:
            self.armed = False
            return None
        self.count += 1
        self.deadline = now + timedelta(minutes=self.after_min)
        return {"action": "wake.now", "level": self.count,
                "reason": f"No unlock detected after dismissal (attempt {self.count} of {self.max_rewakes}), sir."}


@dataclass
class FocusTracker:
    grace_s: int = FOCUS_GRACE_S
    escalate_s: int = FOCUS_ESCALATE_S
    cooldown_s: int = FOCUS_NUDGE_COOLDOWN_S
    apps: frozenset = DISTRACTING_APPS
    since: datetime | None = None
    nudged_at: datetime | None = None
    violated: bool = False

    def update(self, now: datetime, *, focus_active: bool, screen_on: bool,
               foreground: str | None) -> list[dict[str, Any]]:
        bad = focus_active and screen_on and foreground in self.apps
        if not bad:
            self.since = None
            self.nudged_at = None
            self.violated = False
            return []
        if self.since is None:
            self.since = now
            return []
        acts: list[dict[str, Any]] = []
        elapsed = (now - self.since).total_seconds()
        if self.nudged_at is None:
            if elapsed > self.grace_s:
                self.nudged_at = now
                acts.append({"action": "focus.nudge", "app": foreground,
                             "text": "Sir, you are in a focus block. Close the app and return to the task."})
        else:
            since_nudge = (now - self.nudged_at).total_seconds()
            if not self.violated and since_nudge > self.escalate_s:
                self.violated = True
                acts.append({"action": "focus.violation", "app": foreground, "minutes": round(elapsed / 60)})
            elif self.violated and since_nudge > self.cooldown_s + self.escalate_s:
                self.nudged_at = now
                self.violated = False
                acts.append({"action": "focus.nudge", "app": foreground,
                             "text": "Still here, sir. The focus block is active."})
        return acts


def active_focus_block(now: datetime, blocks: list[dict[str, Any]]) -> bool:
    for b in blocks:
        s, e = b.get("start"), b.get("end")
        if isinstance(s, str):
            s = _parse_dt(s, now.date())
        if isinstance(e, str):
            e = _parse_dt(e, now.date())
        if isinstance(s, datetime) and isinstance(e, datetime) and s <= now < e:
            return True
    return False
