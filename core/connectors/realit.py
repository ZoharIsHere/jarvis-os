"""Gymnasia Realit public website scraper. No secrets. UNVERIFIED selectors/paths - tolerates failure.

snapshot() keys (public):
  announcements  [{"title","date","url"}]  latest items (existing)
  events         [{"id": "realit:<hash>", "kind": "test"|"change", "title": short Hebrew (<=70), "date_iso": str|None,
                   "url", "source": "realit"}]  announcements that mention a test or a schedule change (Hebrew
                   keywords, see _util.classify_school_text); date_iso is parsed from the title when it holds a date.
  error          only when the site failed
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from core.connectors import _util as U
from core.connectors.base import Connector, register
from core.tools.registry import Tier, tool

CONFIG: dict[str, Any] = {
    "base": "https://www.realit.org.il",              # NEEDS VERIFICATION
    "pages": ["/"],                                    # NEEDS VERIFICATION: add news/calendar paths, e.g. "/news"
    "item_selectors": ["article", ".post", ".news-item", ".entry", "li.item"],  # tried in order
    "title_selectors": ["h1 a", "h2 a", "h3 a", "h2", "h3", "a"],
    "date_selectors": ["time", ".date", ".post-date"],
    "max_items": 12,
}


def parse_items(html: str, base: str) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup  # lazy
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    for sel in CONFIG["item_selectors"]:
        nodes = soup.select(sel)
        for n in nodes:
            title_el = next((t for s in CONFIG["title_selectors"] if (t := n.select_one(s)) and t.get_text(strip=True)), None)
            if not title_el:
                continue
            a = title_el if title_el.name == "a" else (title_el.find("a") or n.find("a"))
            date_el = next((d for s in CONFIG["date_selectors"] if (d := n.select_one(s))), None)
            items.append({"title": U.clip(title_el.get_text(" ", strip=True), 160),
                          "date": (date_el.get("datetime") or date_el.get_text(strip=True)) if date_el else None,
                          "url": urljoin(base, a["href"]) if a and a.get("href") else None})
        if items:
            break
    seen, out = set(), []
    for i in items:
        if i["title"] not in seen:
            seen.add(i["title"])
            out.append(i)
    return out[: CONFIG["max_items"]]


class RealitConnector(Connector):
    id = "realit"
    name = "Gymnasia Realit (public site)"
    private = False
    refresh_minutes = 180
    secrets: list = []

    async def announcements(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        async with U.client() as c:
            for path in CONFIG["pages"]:
                r = await c.get(urljoin(CONFIG["base"], path))
                r.raise_for_status()
                out.extend(parse_items(r.text, CONFIG["base"]))
        return out[: CONFIG["max_items"]]

    @staticmethod
    def events(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for it in items:
            kind = U.classify_school_text(it.get("title"))
            if kind:
                out.append({"id": U.stable_id("realit", it.get("title"), it.get("url")), "kind": kind,
                            "title": U.clip(it.get("title"), 70),
                            "date_iso": U.extract_date(it.get("title")) or U.extract_date(it.get("date")),
                            "url": it.get("url"), "source": "realit"})
        return out

    async def health(self) -> tuple[bool, str | None]:
        try:
            async with U.client() as c:
                r = await c.get(CONFIG["base"])
                r.raise_for_status()
            return True, None
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            items = await self.announcements()
            return {"announcements": items, "events": self.events(items)}
        except Exception as e:  # noqa: BLE001
            return {"announcements": [], "error": U.describe_http_error(e)}


realit = register(RealitConnector())


@tool(name="realit_announcements", tier=Tier.SAFE, private=False,
      description="Latest announcements/news from the Gymnasia Realit school website.",
      schema={"type": "object", "properties": {}})
async def realit_announcements(**_: Any) -> dict[str, Any]:
    s = await realit.snapshot()
    return {"ok": "error" not in s, **s}
