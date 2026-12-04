"""Sunrise and sunset without a dependency (NOAA approximation, good to about 2 minutes)."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jerusalem")
LAT, LON = 31.9730, 34.7925  # Rishon LeZion, same as the weather connector


def sun_times(day: date, lat: float = LAT, lon: float = LON, tz: ZoneInfo = TZ) -> tuple[str, str] | None:
    """(sunrise, sunset) as HH:MM local time, or None in polar edge cases."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    lat_r = math.radians(lat)
    cos_h = (math.cos(math.radians(90.833)) / (math.cos(lat_r) * math.cos(decl))) - math.tan(lat_r) * math.tan(decl)
    if not -1 <= cos_h <= 1:
        return None
    ha = math.degrees(math.acos(cos_h))
    rise_min = 720 - 4 * (lon + ha) - eqtime  # minutes after UTC midnight
    set_min = 720 - 4 * (lon - ha) - eqtime
    base = datetime.combine(day, time.min, tzinfo=timezone.utc)

    def fmt(minutes: float) -> str:
        local = (base + timedelta(minutes=minutes)).astimezone(tz)
        local += timedelta(seconds=30)  # round to nearest minute
        return local.strftime("%H:%M")

    return fmt(rise_min), fmt(set_min)
