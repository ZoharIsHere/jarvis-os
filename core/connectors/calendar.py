"""Google Calendar via secret iCal address(es). READ-ONLY by design (no write tools).

snapshot() keys (public, private=False):
  now             ISO minute timestamp, Israel time
  today           [{"start": "HH:MM"|None, "end": "HH:MM"|None, "title": str, "all_day": bool}] today's events in
                  start order (all-day events first, start/end None). Events that began earlier and still
                  overlap today are included.
  tomorrow_first  {"start": "HH:MM", "end": "HH:MM", "title": str} first timed event tomorrow, or None
  next_7_days     [{"title","start","end" (ISO),"all_day","location"}] at most 30 events (existing key)
  error           only when every calendar failed
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret
from core.tools.registry import Tier, tool

FOCUS_WORDS = ("focus", "study", "למידה", "לימוד")


class CalendarConnector(Connector):
    id = "calendar"
    name = "Google Calendar"
    private = False
    refresh_minutes = 10
    secrets = [SecretSpec(
        name="GOOGLE_CALENDAR_ICS_URL",
        label='Google Calendar: Settings → click your calendar → "Secret address in iCal format". '
              "Paste it here (several calendars: separate with commas). Read-only.",
        help_url="https://calendar.google.com/calendar/u/0/r/settings")]

    @staticmethod
    def urls() -> list[str]:
        raw = get_secret("GOOGLE_CALENDAR_ICS_URL") or ""
        out = []
        for u in re.split(r"[,\s]+", raw):
            u = u.strip()
            if u.startswith("webcal://"):
                u = "https://" + u[len("webcal://"):]
            if u.startswith("http"):
                out.append(u)
        return out

    async def _fetch_all(self) -> list[str]:
        urls = self.urls()
        if not urls:
            raise U.ConnectorError("GOOGLE_CALENDAR_ICS_URL is not set")
        texts = []
        async with U.client() as c:
            for u in urls:
                r = await c.get(u)
                r.raise_for_status()
                texts.append(r.text)
        return texts

    @staticmethod
    def _norm(v: Any) -> tuple[datetime, bool]:
        """-> (aware datetime in Jerusalem, all_day)."""
        if isinstance(v, datetime):
            if v.tzinfo is None:
                v = v.replace(tzinfo=U.TZ)
            return v.astimezone(U.TZ), False
        if isinstance(v, date):
            return datetime.combine(v, time.min, tzinfo=U.TZ), True
        raise ValueError("bad date")

    def parse(self, texts: list[str], start: datetime, end: datetime) -> list[dict[str, Any]]:
        import recurring_ical_events  # lazy
        from icalendar import Calendar
        events: list[dict[str, Any]] = []
        for t in texts:
            try:
                cal = Calendar.from_ical(t)
                found = recurring_ical_events.of(cal).between(start, end)
            except Exception:
                continue
            for ev in found:
                try:
                    s, allday = self._norm(ev.get("DTSTART").dt)
                    e_raw = ev.get("DTEND")
                    e = self._norm(e_raw.dt)[0] if e_raw else (s + timedelta(days=1 if allday else 0))
                except Exception:
                    continue
                events.append({"title": U.clip(str(ev.get("SUMMARY", "")), 120), "start": s.isoformat(),
                               "end": e.isoformat(), "all_day": allday,
                               "location": U.clip(str(ev.get("LOCATION", "")), 80) or None,
                               "_s": s, "_e": e})
        events.sort(key=lambda x: x["_s"])
        return events

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return self.parse(await self._fetch_all(), start, end)

    @staticmethod
    def public(evs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: v for k, v in e.items() if not k.startswith("_")} for e in evs]

    @staticmethod
    def brief_view(evs: list[dict[str, Any]], n: datetime) -> dict[str, Any]:
        """today[] and tomorrow_first for the morning brief (see module docstring)."""
        d0 = datetime.combine(n.date(), time.min, tzinfo=U.TZ)
        d1, d2 = d0 + timedelta(days=1), d0 + timedelta(days=2)

        def row(e: dict[str, Any]) -> dict[str, Any]:
            if e["all_day"]:
                return {"start": None, "end": None, "title": e["title"], "all_day": True}
            return {"start": U.hhmm(e["_s"]), "end": U.hhmm(e["_e"]), "title": e["title"], "all_day": False}

        today = [row(e) for e in evs if e["_e"] > d0 and e["_s"] < d1 and (e["_e"] > e["_s"] or e["_s"] >= d0)]
        today.sort(key=lambda r: (r["start"] is not None, r["start"] or ""))
        tom = next((e for e in evs if not e["all_day"] and d1 <= e["_s"] < d2), None)
        return {"today": today, "tomorrow_first": row(tom) if tom else None}

    async def health(self) -> tuple[bool, str | None]:
        try:
            await self._fetch_all()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            n = U.now()
            evs = await self.events(n.replace(hour=0, minute=0, second=0, microsecond=0),
                                    n + timedelta(days=7))
            return {"now": n.isoformat(timespec="minutes"), **self.brief_view(evs, n),
                    "next_7_days": self.public(evs)[:30]}
        except Exception as e:  # noqa: BLE001
            return {"error": U.describe_http_error(e)}


calendar = register(CalendarConnector())


def free_slots(evs: list[dict[str, Any]], day: date, min_minutes: int, start_hour: int,
               end_hour: int, not_before: datetime | None = None) -> list[dict[str, Any]]:
    w_start = datetime.combine(day, time(start_hour), tzinfo=U.TZ)
    w_end = datetime.combine(day, time(end_hour), tzinfo=U.TZ)
    cur = max(w_start, not_before) if not_before else w_start
    busy = sorted(((e["_s"], e["_e"]) for e in evs if not e["all_day"] and e["_e"] > w_start
                   and e["_s"] < w_end), key=lambda x: x[0])
    slots = []
    for bs, be in busy:
        if bs - cur >= timedelta(minutes=min_minutes):
            slots.append((cur, bs))
        cur = max(cur, be)
    if w_end - cur >= timedelta(minutes=min_minutes):
        slots.append((cur, w_end))
    return [{"start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes"),
             "minutes": int((b - a).total_seconds() // 60)} for a, b in slots]


@tool(name="calendar_upcoming", tier=Tier.SAFE, private=False,
      description="Upcoming calendar events for the next N days (default 3, max 30). Read-only.",
      schema={"type": "object", "properties": {"days": {"type": "integer"}}})
async def calendar_upcoming(days: int = 3, **_: Any) -> dict[str, Any]:
    try:
        n = U.now()
        evs = await calendar.events(n, n + timedelta(days=max(1, min(int(days), 30))))
        return {"ok": True, "events": calendar.public(evs)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="calendar_free_slots", tier=Tier.SAFE, private=False,
      description="Free time slots on a day (YYYY-MM-DD, default today) of at least min_minutes "
                  "between start_hour and end_hour (default 08-22).",
      schema={"type": "object", "properties": {"date": {"type": "string"}, "min_minutes": {"type": "integer"},
                                               "start_hour": {"type": "integer"}, "end_hour": {"type": "integer"}}})
async def calendar_free_slots(date: str | None = None, min_minutes: int = 30, start_hour: int = 8,  # noqa: A002
                              end_hour: int = 22, **_: Any) -> dict[str, Any]:
    try:
        n = U.now()
        day = datetime.fromisoformat(date).date() if date else n.date()
        s = datetime.combine(day, time.min, tzinfo=U.TZ)
        evs = await calendar.events(s, s + timedelta(days=1))
        nb = n if day == n.date() else None
        return {"ok": True, "date": day.isoformat(),
                "slots": free_slots(evs, day, int(min_minutes), int(start_hour), int(end_hour), nb)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="calendar_focus_blocks_now", tier=Tier.SAFE, private=False,
      description="Is a focus/study block active right now? (events titled focus/study/למידה/לימוד). "
                  "Also returns the next focus block today.",
      schema={"type": "object", "properties": {}})
async def calendar_focus_blocks_now(**_: Any) -> dict[str, Any]:
    try:
        n = U.now()
        evs = await calendar.events(n.replace(hour=0, minute=0, second=0, microsecond=0),
                                    n + timedelta(days=1))
        focus = [e for e in evs if any(w in e["title"].lower() for w in FOCUS_WORDS) and not e["all_day"]]
        active = [e for e in focus if e["_s"] <= n < e["_e"]]
        nxt = next((e for e in focus if e["_s"] > n), None)
        return {"ok": True, "active": bool(active), "current": calendar.public(active),
                "next": calendar.public([nxt])[0] if nxt else None}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}
