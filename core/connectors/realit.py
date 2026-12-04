"""Gymnasia Realit timetable (public Shahaf site, realit.shahaf.site). No login.

The school's own site (realit.org.il) is no longer used: its content is stale and, as of Dec 2026, it carries
pages unrelated to the school. Its "לוח מבחנים" link points here (realit.iscool.co.il -> realit.shahaf.site).

Setup: REALIT_CLASS (e.g. "יב-3"). Optional:
  REALIT_SKIP      comma-separated words; an exam whose subject contains any of them is dropped
                   (subjects you don't take: "מתמטיקה, משני, ביולוגיה, מוגבר").
  REALIT_TEACHERS  comma-separated "subject:teacher" pairs ("פיזיקה:תבל רמי"); for that subject only rows with that
                   teacher, or with no teacher (bagrut rows), are kept.

snapshot() keys (public):
  class          the class label used, e.g. "יב - 4"
  announcements  [{"title","date","url"}]       general messages tab
  events         [{"id": "realit:<hash>", "kind": "test"|"change", "title" (<=70), "subject", "date_iso",
                   "lesson", "url", "source": "realit"}]
  updated        the site's own "updated at" text
  error          only when the site failed
"""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret
from core.tools.registry import Tier, tool

CONFIG: dict[str, Any] = {
    "base": "https://realit.shahaf.site/",
    "tabs": {"exams": "test", "changes": "change", "messages": None},
    "max_events": 30,
    "max_announcements": 8,
}
CLASS_KEY, TEACHERS_KEY, SKIP_KEY = "REALIT_CLASS", "REALIT_TEACHERS", "REALIT_SKIP"
_HEB_PREFIX = re.compile(r"^(?:ב|ו|ה|ל)")

_DATE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})")
_LESSON = re.compile(r"שיעור\s+(\d{1,2})")
_TEACHER = re.compile(r"בקבוצה של\s+([^,]+)")


def norm_class(label: Any) -> str:
    """'יב - 4', 'יב-4', ' יב 4 ' -> 'יב-4'."""
    s = re.sub(r"[\s\-–]+", "-", str(label or "").strip())
    return s.strip("-")


def class_options(html: str) -> dict[str, str]:
    """{normalised label: cls value} from the class picker."""
    from bs4 import BeautifulSoup  # lazy
    soup = BeautifulSoup(html, "html.parser")
    return {norm_class(o.get_text(strip=True)): o.get("value") for o in soup.select("select[name=cls] option")
            if o.get("value")}


def parse_list(html: str) -> tuple[list[dict[str, Any]], str | None]:
    """Rows of a changes / exams / messages tab, plus the 'updated at' text."""
    from bs4 import BeautifulSoup  # lazy
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for li in soup.select("li.ChangesInfo"):
        text = li.get_text(" ", strip=True)
        b = li.find("b")
        m = _DATE.match(text)
        iso = None
        if m:
            try:
                iso = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                iso = None
        lesson = _LESSON.search(text)
        teacher = _TEACHER.search(text)
        rows.append({"date_iso": iso, "subject": b.get_text(" ", strip=True) if b else None,
                     "lesson": int(lesson.group(1)) if lesson else None,
                     "teacher": teacher.group(1).strip() if teacher else None, "text": text})
    upd = soup.select_one(".UpdateDate")
    return rows, (re.sub(r"\s+", " ", upd.get_text(" ", strip=True)) if upd else None)


def _list(key: str) -> list[str]:
    return [t.strip() for t in re.split(r"[,\n]", get_secret(key) or "") if t.strip()]


def _teachers() -> dict[str, str]:
    out = {}
    for pair in _list(TEACHERS_KEY):
        if ":" in pair:
            subj, teacher = (x.strip() for x in pair.split(":", 1))
            if subj and teacher:
                out[subj] = teacher
    return out


def _mentions(subject: str, word: str) -> bool:
    """'בגרות בפיזיקה' mentions 'פיזיקה'; spelling variants פיסיקה/פיזיקה count as one."""
    norm = lambda x: x.replace("פיסיקה", "פיזיקה")  # noqa: E731
    return any(_HEB_PREFIX.sub("", w) == norm(word) or w == norm(word) or norm(word) in w
               for w in norm(subject).split())


def keep_exam(subject: str, teacher: str | None, skip: list[str], teachers: dict[str, str]) -> bool:
    if any(_mentions(subject, w) for w in skip):
        return False
    for subj, mine in teachers.items():
        if _mentions(subject, subj) and teacher and mine not in teacher:
            return False
    return True


class RealitConnector(Connector):
    id = "realit"
    name = "Gymnasia Realit (timetable, exams, changes)"
    private = False
    refresh_minutes = 120
    secrets = [
        SecretSpec(CLASS_KEY, "Your class at the Gymnasia Realit, e.g. יב-4", CONFIG["base"], required=True),
        SecretSpec(SKIP_KEY, "Optional: subjects you don't take, comma-separated (e.g. מתמטיקה, משני)",
                   CONFIG["base"], required=False),
        SecretSpec(TEACHERS_KEY, "Optional: subject:teacher pairs, comma-separated (e.g. פיזיקה:תבל רמי)",
                   CONFIG["base"], required=False),
    ]

    async def _resolve(self, c: Any) -> tuple[str, str]:
        want = norm_class(get_secret(CLASS_KEY))
        if not want:
            raise LookupError("Class not set")
        r = await c.get(CONFIG["base"], params={"tab": "exams"})
        r.raise_for_status()
        opts = class_options(r.text)
        if want not in opts:
            raise LookupError(f"Class {want} not found on the timetable site")
        return want, opts[want]

    async def health(self) -> tuple[bool, str | None]:
        if not norm_class(get_secret(CLASS_KEY)):
            return False, "Choose your class in setup"
        try:
            async with U.client() as c:
                await self._resolve(c)
            return True, None
        except LookupError as e:
            return False, str(e)
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            async with U.client() as c:
                label, cls = await self._resolve(c)
                tabs: dict[str, tuple[list[dict[str, Any]], str | None]] = {}
                for tab in CONFIG["tabs"]:
                    r = await c.get(CONFIG["base"], params={"cls": cls, "tab": tab})
                    r.raise_for_status()
                    tabs[tab] = parse_list(r.text)
                    await asyncio.sleep(0.3)  # be gentle with a small school site
        except Exception as e:  # noqa: BLE001
            msg = str(e) if isinstance(e, LookupError) else U.describe_http_error(e)
            return {"announcements": [], "events": [], "error": msg}
        teachers, skip = _teachers(), _list(SKIP_KEY)
        today = datetime.now().date().isoformat()
        events, seen = [], set()
        for tab, kind in CONFIG["tabs"].items():
            if not kind:
                continue
            for row in tabs[tab][0]:
                if row["date_iso"] and row["date_iso"] < today:
                    continue
                subject = row["subject"] or U.clip(row["text"], 40)
                if not keep_exam(subject, row["teacher"], skip, teachers):
                    continue
                key = (kind, row["date_iso"], subject, row["lesson"])
                if key in seen:  # same exam listed once per group
                    continue
                seen.add(key)
                title = subject if kind == "test" else U.clip(row["text"], 70)
                events.append({"id": U.stable_id("realit", kind, row["date_iso"], subject, row["lesson"]),
                               "kind": kind, "title": U.clip(title, 70), "subject": subject,
                               "date_iso": row["date_iso"], "lesson": row["lesson"],
                               "url": f"{CONFIG['base']}?cls={cls}&tab={tab}", "source": "realit"})
        events.sort(key=lambda e: e["date_iso"] or "9999")
        ann = [{"title": U.clip(r["text"], 160), "date": r["date_iso"], "url": f"{CONFIG['base']}?cls={cls}&tab=messages"}
               for r in tabs["messages"][0]][: CONFIG["max_announcements"]]
        return {"class": label, "announcements": ann, "events": events[: CONFIG["max_events"]],
                "updated": tabs["exams"][1]}


realit = register(RealitConnector())


@tool(name="realit_announcements", tier=Tier.SAFE, private=False,
      description="Gymnasia Realit: upcoming exams, timetable changes and general messages for your class.",
      schema={"type": "object", "properties": {}})
async def realit_announcements(**_: Any) -> dict[str, Any]:
    s = await realit.snapshot()
    return {"ok": "error" not in s, **s}
