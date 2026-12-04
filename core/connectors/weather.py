"""Weather via free Open-Meteo (no key). Rishon LeZion.

snapshot() keys (public):
  place   "Rishon LeZion"
  now     {"temp_c","feels_c","wind_kmh","sky" (English),"sky_he" (short Hebrew)}
  days    [{"date","max_c","min_c","rain_pct","sky","sky_he","sunrise":"HH:MM","sunset":"HH:MM"}] 3 days, today first
  today   {"now_c","max_c","summary_he","sunrise","sunset"}  flat view for the morning brief (None where unknown)
"""
from __future__ import annotations

from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, register
from core.tools.registry import Tier, tool

URL = "https://api.open-meteo.com/v1/forecast"
LAT, LON = 31.9730, 34.7925
WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog", 51: "drizzle",
       53: "drizzle", 55: "drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 80: "showers",
       81: "showers", 82: "heavy showers", 95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm"}

WMO_HE = {0: "בהיר", 1: "בהיר ברובו", 2: "מעונן חלקית", 3: "מעונן", 45: "ערפל", 48: "ערפל", 51: "טפטוף",
          53: "טפטוף", 55: "טפטוף", 56: "טפטוף קפוא", 57: "טפטוף קפוא", 61: "גשם קל", 63: "גשם", 65: "גשם כבד",
          66: "גשם קפוא", 67: "גשם קפוא", 71: "שלג קל", 73: "שלג", 75: "שלג כבד", 80: "ממטרים", 81: "ממטרים",
          82: "ממטרים עזים", 95: "סופת רעמים", 96: "סופת רעמים", 99: "סופת רעמים"}


def _hhmm(v: Any) -> str | None:
    """Open-Meteo local ISO ('2026-12-04T06:24') -> 'HH:MM'."""
    s = str(v or "")
    return s[11:16] if len(s) >= 16 and s[13] == ":" else None


def _at(lst: Any, i: int) -> Any:
    return lst[i] if isinstance(lst, list) and i < len(lst) else None


class WeatherConnector(Connector):
    id = "weather"
    name = "Weather (Open-Meteo)"
    private = False
    refresh_minutes = 60
    secrets: list = []

    async def _fetch(self) -> dict[str, Any]:
        params = {"latitude": LAT, "longitude": LON, "timezone": "Asia/Jerusalem", "forecast_days": 3,
                  "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
                  "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset"}
        async with U.client() as c:
            r = await c.get(URL, params=params)
            r.raise_for_status()
            return r.json()

    async def health(self) -> tuple[bool, str | None]:
        try:
            await self._fetch()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            d = await self._fetch()
            cur, day = d.get("current", {}), d.get("daily", {})
            out: dict[str, Any] = {"place": "Rishon LeZion", "now": {
                "temp_c": cur.get("temperature_2m"), "feels_c": cur.get("apparent_temperature"),
                "wind_kmh": cur.get("wind_speed_10m"), "sky": WMO.get(cur.get("weather_code"), "unknown"),
                "sky_he": WMO_HE.get(cur.get("weather_code"))}}
            out["days"] = [{"date": dt, "max_c": day["temperature_2m_max"][i], "min_c": day["temperature_2m_min"][i],
                            "rain_pct": day["precipitation_probability_max"][i],
                            "sky": WMO.get(day["weather_code"][i], "unknown"),
                            "sky_he": WMO_HE.get(day["weather_code"][i]),
                            "sunrise": _hhmm(_at(day.get("sunrise"), i)), "sunset": _hhmm(_at(day.get("sunset"), i))}
                           for i, dt in enumerate(day.get("time", []))]
            d0 = out["days"][0] if out["days"] else {}
            out["today"] = {"now_c": cur.get("temperature_2m"), "max_c": d0.get("max_c"),
                            "summary_he": WMO_HE.get(cur.get("weather_code")) or d0.get("sky_he"),
                            "sunrise": d0.get("sunrise"), "sunset": d0.get("sunset")}
            return out
        except Exception as e:  # noqa: BLE001
            return {"error": U.describe_http_error(e)}


weather = register(WeatherConnector())


@tool(name="weather_now", tier=Tier.SAFE, private=False,
      description="Current weather and 3-day forecast for Rishon LeZion.",
      schema={"type": "object", "properties": {}})
async def weather_now(**_: Any) -> dict[str, Any]:
    s = await weather.snapshot()
    return {"ok": "error" not in s, **s}
