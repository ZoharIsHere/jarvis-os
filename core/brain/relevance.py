"""Cheap, deterministic relevance selection for connector context and tool declarations."""
from __future__ import annotations

import re

from core.connectors.base import Connector
from core.tools.registry import ToolSpec

# request keyword -> substrings of connector ids/names it points at
TOPIC_HINTS: dict[str, tuple[str, ...]] = {
    "garmin": ("garmin", "health"), "sleep": ("garmin", "health"), "run": ("garmin", "health"),
    "workout": ("garmin", "health"), "heart": ("garmin", "health"), "hrv": ("garmin", "health"),
    "steps": ("garmin", "health"), "health": ("garmin", "health"), "training": ("garmin", "health"),
    "calendar": ("calendar", "gcal", "google"), "meeting": ("calendar", "gcal", "google"),
    "event": ("calendar", "gcal", "google"), "schedule": ("calendar", "gcal", "google", "notion"),
    "notion": ("notion",), "task": ("notion",), "todo": ("notion",), "project": ("notion",),
    "grade": ("moodle", "lemida", "mashov", "inbar", "school", "gymnasia"),
    "homework": ("moodle", "lemida", "mashov", "inbar", "school", "gymnasia"),
    "assignment": ("moodle", "lemida", "mashov", "inbar", "school", "gymnasia"),
    "exam": ("moodle", "lemida", "mashov", "inbar", "school", "gymnasia"),
    "school": ("moodle", "lemida", "mashov", "inbar", "school", "gymnasia"),
    "lecture": ("moodle", "lemida", "inbar", "school"), "moodle": ("moodle", "lemida"),
    "mashov": ("mashov",), "inbar": ("inbar",), "lemida": ("lemida", "moodle"),
}
BROAD_WORDS = {"today", "tomorrow", "briefing", "brief", "overview", "week", "plan", "agenda",
               "morning", "evening", "status", "everything", "summary", "day"}
_WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def relevant_connectors(request: str, connectors: dict[str, Connector]) -> list[Connector]:
    w = words(request)
    if not connectors:
        return []
    if w & BROAD_WORDS:
        return list(connectors.values())
    chosen: dict[str, Connector] = {}
    for c in connectors.values():
        ident = f"{c.id} {c.name}".lower()
        extra = {k.lower() for k in getattr(c, "keywords", [])}
        if (w & extra) or any(tok in w for tok in words(ident) if len(tok) > 2):
            chosen[c.id] = c
    for word in w:
        for sub in TOPIC_HINTS.get(word, ()):
            for c in connectors.values():
                if sub in f"{c.id} {c.name}".lower():
                    chosen[c.id] = c
    return list(chosen.values())


CORE_TOOLS = {"show_panels", "remember", "recall", "get_time"}


def select_tools(request: str, specs: list[ToolSpec], limit: int) -> list[ToolSpec]:
    """Always offer core tools; fill the rest by keyword overlap so small local models stay focused."""
    if len(specs) <= limit:
        return specs
    w = words(request)
    core = [s for s in specs if s.name in CORE_TOOLS]
    rest = [s for s in specs if s.name not in CORE_TOOLS]

    def score(s: ToolSpec) -> int:
        sw = words(s.name.replace("_", " ") + " " + s.description) | {t.lower() for t in s.tags}
        return len(w & sw)

    rest.sort(key=score, reverse=True)
    return core + rest[: max(0, limit - len(core))]
