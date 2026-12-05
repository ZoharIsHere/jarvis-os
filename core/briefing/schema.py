"""Brief JSON v1 (docs/BRIEF.md section 2) as pydantic v2 models.

Strictness policy: the brief as a whole never fails because of one bad world item. `Brief.world`
is filtered item by item (invalid items are dropped and counted). Everything else is lenient
about missing data (nullable fields) but strict about types, so the phone never gets a shape it
cannot render.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

log = logging.getLogger("jarvis.briefing.schema")

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
WORLD_FIELDS = ("cyber", "ai", "math", "chess", "htb", "projects", "research")
SCHOOL_KINDS = ("grade", "change", "test", "assignment", "announcement")
SCHOOL_SOURCES = ("inbar", "lemida", "mashov", "realit")


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _hhmm(v: str | None) -> str | None:
    if v is None:
        return None
    if not HHMM.match(v):
        raise ValueError("time must be HH:MM")
    return v


class Action(_M):
    label: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=2000)

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        if not re.match(r"^https?://", v):
            raise ValueError("action url must be http(s)")
        return v


class Progress(_M):
    done: int = Field(ge=0)
    total: int = Field(ge=0)


class Lead(_M):
    title: str
    due_iso: str | None = None
    due_label: str | None = None
    progress: Progress | None = None
    context: str | None = None
    why: str | None = None
    action: Action | None = None
    source: str


class Reply(_M):
    id: str
    sender: str = Field(alias="from")
    summary: str
    when_label: str | None = None
    source: Literal["gmail", "lemida", "inbar"]
    action: Action | None = None

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True, populate_by_name=True)


class TodayItem(_M):
    start: str
    end: str | None = None
    title: str
    detail: str | None = None
    source: str | None = None  # "calendar" | "mashov" | "inbar" ...: the phone replaces only its own sources

    _t = field_validator("start", "end")(lambda cls, v: _hhmm(v))


class Sleep(_M):
    start: str | None = None
    end: str | None = None

    _t = field_validator("start", "end")(lambda cls, v: _hhmm(v))


class Daylight(_M):
    sunrise: str | None = None
    sunset: str | None = None

    _t = field_validator("sunrise", "sunset")(lambda cls, v: _hhmm(v))


class Dial(_M):
    sleep: Sleep | None = None
    daylight: Daylight | None = None


class SchoolItem(_M):
    id: str
    kind: Literal["grade", "change", "test", "assignment", "announcement"]
    title: str
    detail: str | None = None
    source: Literal["inbar", "lemida", "mashov", "realit"]
    grade: float | None = None
    due_iso: str | None = None

    @model_validator(mode="after")
    def _grade_rules(self) -> "SchoolItem":
        if self.kind == "grade":
            if self.grade is None or not (0 <= self.grade <= 100):
                raise ValueError("grade must be on the 0-100 scale")
        else:
            self.grade = None
        return self


class ChecklistItem(_M):
    id: str
    kind: Literal["habit", "task"]
    label: str
    done: bool = False


class Weather(_M):
    now_c: int | None = None
    max_c: int | None = None
    summary: str | None = None


class Body(_M):
    sleep_minutes: int | None = None
    sleep_score: int | None = None
    sleep_target_minutes: int | None = None
    body_battery: int | None = None
    weather: Weather | None = None
    screen_limit_minutes: int | None = None


class Source(_M):
    title: str
    url: str

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        if not re.match(r"^https?://", v):
            raise ValueError("source url must be http(s)")
        return v


class Briefing(_M):
    title: str
    summary: str
    points: list[str] = Field(default_factory=list, max_length=4)
    basis: str | None = None


def validate_block(b: Any) -> list[Any]:
    """Block tuples (JSON arrays): p|h|q text; steps caption [steps]; bars caption [[label,value,display,accent]] log."""
    if not isinstance(b, (list, tuple)) or not b or not isinstance(b[0], str):
        raise ValueError("block must be a non-empty array starting with a type")
    kind, rest = b[0], list(b[1:])
    if kind in ("p", "h", "q"):
        if len(rest) != 1 or not isinstance(rest[0], str) or not rest[0].strip():
            raise ValueError(f"{kind} block needs one text")
        return [kind, rest[0]]
    if kind == "steps":
        if len(rest) != 2 or not isinstance(rest[0], str) or not isinstance(rest[1], (list, tuple)) \
                or not rest[1] or not all(isinstance(s, str) and s.strip() for s in rest[1]):
            raise ValueError("steps block needs caption and a list of step texts")
        return [kind, rest[0], list(rest[1])]
    if kind == "bars":
        if len(rest) not in (2, 3) or not isinstance(rest[0], str) or not isinstance(rest[1], (list, tuple)) or not rest[1]:
            raise ValueError("bars block needs caption, rows and optional log flag")
        rows = []
        for r in rest[1]:
            if not isinstance(r, (list, tuple)) or len(r) != 4:
                raise ValueError("bar row is [label, value, display, accent]")
            label, value, display, accent = r
            if not isinstance(label, str) or isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not isinstance(display, str) or not isinstance(accent, bool):
                raise ValueError("bad bar row types")
            rows.append([label, value, display, accent])
        log_scale = rest[2] if len(rest) == 3 else False
        if not isinstance(log_scale, bool):
            raise ValueError("bars log flag must be boolean")
        return [kind, rest[0], rows, log_scale]
    raise ValueError(f"unknown block type {kind!r}")


class Article(_M):
    title: str
    dek: str | None = None
    minutes: int = Field(ge=1, le=60)
    by: str | None = None
    tldr: list[str]
    blocks: list[Any]
    you: str | None = None
    sources: list[Source] = Field(default_factory=list)

    @field_validator("tldr")
    @classmethod
    def _three(cls, v: list[str]) -> list[str]:
        if len(v) != 3 or not all(isinstance(s, str) and s.strip() for s in v):
            raise ValueError("tldr must be exactly 3 non-empty strings")
        return v

    @field_validator("blocks")
    @classmethod
    def _blocks(cls, v: list[Any]) -> list[Any]:
        if not v:
            raise ValueError("article needs blocks")
        return [validate_block(b) for b in v]


class WorldItem(_M):
    id: str
    field: Literal["cyber", "ai", "math", "chess", "htb", "projects", "research"]
    tag: str
    title: str
    why: str | None = None
    briefing: Briefing
    article: Article


def filter_world(items: Any) -> tuple[list[dict[str, Any]], int]:
    """Validate each world item on its own. Returns (valid items as plain dicts, dropped count)."""
    if not isinstance(items, (list, tuple)):
        return [], 0 if items is None else 1
    good: list[dict[str, Any]] = []
    dropped = 0
    seen: set[str] = set()
    for raw in items:
        try:
            it = WorldItem.model_validate(raw)
        except (ValidationError, ValueError, TypeError):
            dropped += 1
            continue
        if it.id in seen:
            dropped += 1
            continue
        seen.add(it.id)
        good.append(it.model_dump(mode="json"))
    if dropped:
        log.info("dropped %d invalid world item(s)", dropped)
    return good, dropped


class RefreshRealit(_M):
    base: str
    cls: str
    skip: list[str] = Field(default_factory=list)
    teachers: dict[str, str] = Field(default_factory=dict)


class RefreshWeather(_M):
    lat: float
    lon: float
    tz: str = "Asia/Jerusalem"


class Refresh(_M):
    """What the phone needs to refresh at 06:30 without the PC (docs/BRIEF.md 5.1). No secrets."""
    realit: RefreshRealit | None = None
    weather: RefreshWeather | None = None
    calendar: bool = False
    gmail: bool = False
    garmin: bool = False


class Brief(_M):
    v: Literal[1] = 1
    issue: int = Field(ge=1)
    for_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    generated_at: str
    school_synced_at: str | None = None
    refreshed_at: str | None = None
    refresh_status: dict[str, str] = Field(default_factory=dict)
    refresh: Refresh | None = None
    name: str = "זהר"
    read_minutes: int = Field(default=1, ge=1, le=60)
    opening: str
    lead: Lead | None = None
    replies: list[Reply] = Field(default_factory=list)
    today: list[TodayItem] = Field(default_factory=list)
    dial: Dial | None = None
    school: list[SchoolItem] = Field(default_factory=list)
    checklist: list[ChecklistItem] = Field(default_factory=list)
    body: Body | None = None
    world: list[dict[str, Any]] = Field(default_factory=list)
    hidden: list[str] = Field(default_factory=list)
    next_issue_label: str | None = None

    @field_validator("world", mode="before")
    @classmethod
    def _world(cls, v: Any) -> list[dict[str, Any]]:
        return filter_world(v)[0]

    @field_validator("school", mode="before")
    @classmethod
    def _school(cls, v: Any) -> Any:
        """A malformed school item is dropped, not fatal."""
        return _drop_invalid(SchoolItem, v)

    @field_validator("replies", mode="before")
    @classmethod
    def _replies(cls, v: Any) -> Any:
        return _drop_invalid(Reply, v)

    @field_validator("today", mode="before")
    @classmethod
    def _today(cls, v: Any) -> Any:
        return _drop_invalid(TodayItem, v)

    @field_validator("checklist", mode="before")
    @classmethod
    def _checklist(cls, v: Any) -> Any:
        return _drop_invalid(ChecklistItem, v)


def _drop_invalid(model: type[BaseModel], items: Any) -> Any:
    if not isinstance(items, (list, tuple)):
        return items
    out = []
    for raw in items:
        try:
            out.append(model.model_validate(raw))
        except (ValidationError, ValueError, TypeError):
            continue
    return out


def validate_brief(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise to the wire shape (JSON-ready dict; `from` key for replies)."""
    out = Brief.model_validate(raw).model_dump(mode="json", by_alias=True)
    if out.get("refresh") is not None and out["refresh"].get("realit") is None:
        out["refresh"].pop("realit", None)   # unresolved class: the key is omitted, not null
    return out
