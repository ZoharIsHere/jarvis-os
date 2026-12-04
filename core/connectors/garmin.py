"""Garmin Connect connector (private). Uses the `garminconnect` lib (sync) via asyncio.to_thread.

Only OAuth/DI tokens are stored (in <data dir>/garmin/), never the password.

snapshot() keys (private=True):
  date                 YYYY-MM-DD
  sleep                {"score": int|None, "hours": float|None, "minutes": int|None,
                        "start": "HH:MM"|None, "end": "HH:MM"|None, "deep_min", "rem_min"}
                       last night's sleep (the session that ended today); start/end in Israel time.
  body_battery         {"now", "high", "low", "at_wake"}  (at_wake = value when the watch detected waking)
  resting_hr, stress_avg, steps, hrv {"last_night_avg","status"}, training_readiness {"score","level"},
  activities_7d        [{"name","type","start","km","min","avg_hr","kcal"}]
Keys are absent when Garmin returned nothing for them.
"""
from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.tools.registry import Tier, tool

BACKOFF_SECONDS = [20, 60]          # waits between retries on 429 (tests set to [])
COOLDOWN_SECONDS = 15 * 60          # after exhausting retries, don't touch Garmin for this long


class GarminRateLimited(U.ConnectorError):
    pass


def _garmin_cls():
    from garminconnect import Garmin  # lazy
    return Garmin


def _is_rate_limit(e: BaseException) -> bool:
    n = type(e).__name__.lower()
    return "toomanyrequests" in n or "429" in str(e) or "too many requests" in str(e).lower()


def _is_auth(e: BaseException) -> bool:
    n = type(e).__name__.lower()
    return "authentication" in n or "401" in str(e) or "invalid" in str(e).lower() and "credential" in str(e).lower()


def _ts_hhmm(dto: dict[str, Any], gmt_key: str, local_key: str) -> str | None:
    """Garmin gives epoch ms. The GMT key is real UTC; the 'Local' key is the wall clock encoded as if UTC."""
    from datetime import datetime, timezone
    try:
        if dto.get(gmt_key):
            return U.hhmm(datetime.fromtimestamp(dto[gmt_key] / 1000, tz=timezone.utc))
        if dto.get(local_key):
            return datetime.fromtimestamp(dto[local_key] / 1000, tz=timezone.utc).strftime("%H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        pass
    return None


def _save_tokens(api: Any, tokdir: Path) -> None:
    """lib versions differ: newer = api.client.dump, older = api.garth.dump."""
    tokdir.mkdir(parents=True, exist_ok=True)
    for holder in ("client", "garth"):
        obj = getattr(api, holder, None)
        if obj is not None and hasattr(obj, "dump"):
            obj.dump(str(tokdir))
            return


class GarminConnector(Connector):
    id = "garmin"
    name = "Garmin"
    private = True
    refresh_minutes = 60
    secrets = [SecretSpec(
        name="GARMIN_LOGIN",
        label="Garmin Connect email + password (used once to obtain a token; the password is not kept)",
        help_url="https://connect.garmin.com/modern/",
        kind="login")]
    login_fields = [{"name": "username", "label": "Garmin email"},
                    {"name": "password", "label": "Password", "secret": True}]

    def __init__(self) -> None:
        self._api: Any = None

    # ---------- paths / cooldown ----------
    @staticmethod
    def tokdir() -> Path:
        return U.data_dir("garmin")

    def _cool_file(self) -> Path:
        return self.tokdir() / ".cooldown"

    def _check_cooldown(self) -> None:
        try:
            until = float(self._cool_file().read_text())
        except Exception:
            return
        if time.time() < until:
            mins = int((until - time.time()) / 60) + 1
            raise GarminRateLimited(f"Garmin rate-limited (429). Cooling down; try again in ~{mins} min.")

    def _set_cooldown(self) -> None:
        try:
            self._cool_file().write_text(str(time.time() + COOLDOWN_SECONDS))
        except Exception:
            pass

    # ---------- login ----------
    def _login_sync(self, email: str | None, password: str | None) -> Any:
        Garmin = _garmin_cls()
        tokdir = self.tokdir()
        has_tokens = any(tokdir.glob("*.json"))
        last: BaseException | None = None
        for wait in [0, *BACKOFF_SECONDS]:
            if wait:
                time.sleep(wait)
            try:
                if has_tokens and not (email and password):
                    api = Garmin()
                    api.login(str(tokdir))
                else:
                    if not (email and password):
                        raise U.ConnectorError("Garmin not set up - enter email + password in setup")
                    api = Garmin(email, password)
                    api.login()
                    _save_tokens(api, tokdir)
                return api
            except Exception as e:  # noqa: BLE001
                last = e
                if _is_rate_limit(e):
                    continue
                if isinstance(e, U.ConnectorError):
                    raise
                if _is_auth(e):
                    raise U.ConnectorError("Garmin rejected the email/password (or MFA is required)") from e
                raise U.ConnectorError(f"Garmin login failed: {U.clip(e, 120)}") from e
        self._set_cooldown()
        raise GarminRateLimited("Garmin rate-limited (429) - too many logins. Wait ~15 minutes, then retry.") from last

    async def login(self, **fields: Any) -> None:
        self._check_cooldown()
        email = fields.get("username") or fields.get("email")
        pw = fields.get("password")
        self._api = await asyncio.to_thread(self._login_sync, email, pw)

    async def _get_api(self) -> Any:
        if self._api is None:
            self._check_cooldown()
            self._api = await asyncio.to_thread(self._login_sync, None, None)
        return self._api

    # ---------- data ----------
    @staticmethod
    def _safe(fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:  # noqa: BLE001
            if _is_rate_limit(e):
                raise GarminRateLimited("Garmin rate-limited (429) - try later") from e
            return None

    def _collect(self, api: Any) -> dict[str, Any]:
        today = U.now().date().isoformat()
        out: dict[str, Any] = {"date": today}
        sl = self._safe(api.get_sleep_data, today) or {}
        d = sl.get("dailySleepDTO") or {}
        if d:
            score = (((d.get("sleepScores") or {}).get("overall")) or {}).get("value")
            secs = d.get("sleepTimeSeconds") or 0
            out["sleep"] = {"score": score, "hours": round(secs / 3600, 2) if secs else None,
                            "minutes": round(secs / 60) if secs else None,
                            "start": _ts_hhmm(d, "sleepStartTimestampGMT", "sleepStartTimestampLocal"),
                            "end": _ts_hhmm(d, "sleepEndTimestampGMT", "sleepEndTimestampLocal"),
                            "deep_min": round((d.get("deepSleepSeconds") or 0) / 60),
                            "rem_min": round((d.get("remSleepSeconds") or 0) / 60)}
        us = self._safe(api.get_user_summary, today) or {}
        if us:
            out["resting_hr"] = us.get("restingHeartRate")
            out["stress_avg"] = us.get("averageStressLevel")
            out["body_battery"] = {"now": us.get("bodyBatteryMostRecentValue"),
                                   "high": us.get("bodyBatteryHighestValue"),
                                   "low": us.get("bodyBatteryLowestValue"),
                                   "at_wake": us.get("bodyBatteryAtWakeTime")}
            out["steps"] = us.get("totalSteps")
        hrv = self._safe(api.get_hrv_data, today) or {}
        hs = hrv.get("hrvSummary") or {}
        if hs:
            out["hrv"] = {"last_night_avg": hs.get("lastNightAvg"), "status": hs.get("status")}
        tr = self._safe(getattr(api, "get_training_readiness", lambda *_: None), today)
        if tr:
            first = tr[0] if isinstance(tr, list) else tr
            out["training_readiness"] = {"score": first.get("score"), "level": first.get("level")}
        out["activities_7d"] = self._activities(api, 7)
        return out

    def _activities(self, api: Any, days: int) -> list[dict[str, Any]]:
        end = U.now().date()
        acts = self._safe(api.get_activities_by_date, (end - timedelta(days=days)).isoformat(),
                          end.isoformat()) or []
        res = []
        for a in acts[:15]:
            res.append({"name": U.clip(a.get("activityName"), 60),
                        "type": (a.get("activityType") or {}).get("typeKey"),
                        "start": a.get("startTimeLocal"),
                        "km": round((a.get("distance") or 0) / 1000, 2),
                        "min": round((a.get("duration") or 0) / 60, 1),
                        "avg_hr": a.get("averageHR"), "kcal": a.get("calories")})
        return res

    async def health(self) -> tuple[bool, str | None]:
        try:
            await self._get_api()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            api = await self._get_api()
            return await asyncio.to_thread(self._collect, api)
        except Exception as e:  # noqa: BLE001
            return {"error": U.describe_http_error(e)}


garmin = register(GarminConnector())


@tool(name="garmin_today", tier=Tier.SAFE, private=True,
      description="Today's Garmin health data: sleep, body battery, resting HR, stress, HRV, readiness.",
      schema={"type": "object", "properties": {}})
async def garmin_today(**_: Any) -> dict[str, Any]:
    s = await garmin.snapshot()
    s.pop("activities_7d", None)
    return {"ok": "error" not in s, **s}


@tool(name="garmin_activities", tier=Tier.SAFE, private=True,
      description="Recent Garmin activities (default last 7 days).",
      schema={"type": "object", "properties": {"days": {"type": "integer"}}})
async def garmin_activities(days: int = 7, **_: Any) -> dict[str, Any]:
    try:
        api = await garmin._get_api()
        acts = await asyncio.to_thread(garmin._activities, api, max(1, min(int(days), 60)))
        return {"ok": True, "activities": acts}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": U.describe_http_error(e)}
