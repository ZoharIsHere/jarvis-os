"""Notion connector (API version 2025-09-03: databases own one or more *data sources*). private=False.

snapshot() keys:
  date                    YYYY-MM-DD
  tasks_today_or_overdue  [{"id": page_id, "title", "due", "status", "done": False, "source", "url", "kind",
                          "overdue"}] open items dated today or earlier (max 25)
  overdue_count           int
  checklist               [{"id": page_id, "label", "kind": "habit"|"task", "done": bool}] for the brief:
                          every open item dated today or earlier plus items dated today that are already done
                          (max 30, habits first). Page ids are bare Notion ids; the brief prefixes "notion:".
  projects                [{"id","title","url"}]
  *_error                 tasks_error / projects_error when that part failed
Habit detection: a task is kind "habit" when its data source name, or the value of any select / multi-select
property on the page, contains habit / habits / הרגל / הרגלים / routine / שגרה. Everything else is "task".

Setting done state: `await set_task_done(page_id, done=True)` (plain function for the brief module, no confirm,
the caller owns consent) and tool `notion_set_task_done` (CONFIRM tier, for the brain).
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import httpx

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret
from core.tools.registry import Tier, tool

API = "https://api.notion.com"
NOTION_VERSION = "2025-09-03"
DONE_NAMES = {"done", "complete", "completed", "finished", "הושלם", "בוצע", "סיום", "גמור", "הסתיים"}
DONE_GROUPS = {"complete", "completed", "done"}
PROJECT_WORDS = ("project", "projects", "פרויקט", "פרויקטים", "hub")
HABIT_WORDS = ("habit", "הרגל", "routine", "שגרה")


class NotionConnector(Connector):
    id = "notion"
    name = "Notion"
    private = False
    refresh_minutes = 15
    secrets = [SecretSpec(
        name="NOTION_TOKEN",
        label="Notion integration token (create an internal integration, copy the secret, "
              "then share your task pages/databases with it via ••• → Connections)",
        help_url="https://www.notion.so/profile/integrations")]

    def __init__(self) -> None:
        self._sources: list[dict[str, Any]] | None = None

    # ---------- HTTP ----------
    async def _req(self, method: str, path: str, body: dict | None = None) -> dict[str, Any]:
        token = get_secret("NOTION_TOKEN")
        if not token:
            raise U.ConnectorError("NOTION_TOKEN is not set")
        headers = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION,
                   "Content-Type": "application/json"}
        async with U.client(headers=headers) as c:
            for attempt in range(3):
                r = await c.request(method, API + path, json=body)
                if r.status_code == 429 and attempt < 2:
                    await asyncio.sleep(min(float(r.headers.get("Retry-After", 1)), 5))
                    continue
                break
        if r.status_code == 401:
            raise U.ConnectorError("Notion rejected the token (401) - re-paste NOTION_TOKEN")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", "")
            except Exception:
                msg = ""
            raise U.ConnectorError(f"Notion error {r.status_code}: {U.clip(msg, 160)}")
        return r.json()

    # ---------- discovery ----------
    @staticmethod
    def _title(obj: dict) -> str:
        t = obj.get("title")
        if isinstance(t, list):  # data source / database title
            return "".join(x.get("plain_text", "") for x in t)
        for p in (obj.get("properties") or {}).values():  # page
            if p.get("type") == "title":
                return "".join(x.get("plain_text", "") for x in p.get("title", []))
        return ""

    @staticmethod
    def _analyze(ds: dict) -> dict[str, Any] | None:
        """Pick title/date/status|checkbox props. Returns None if not a task-like source."""
        props = ds.get("properties") or {}
        title = date = status = check = None
        tags: list[str] = []
        for name, p in props.items():
            t = p.get("type")
            if t in ("select", "multi_select"):
                tags.append(name)
            if t == "title":
                title = name
            elif t == "date" and date is None:
                date = name
            elif t == "status" and status is None:
                status = name
            elif t == "checkbox" and check is None:
                check = name
        if not (date and (status or check)):
            return None
        done: set[str] = set(DONE_NAMES)
        if status:
            cfg = props[status].get("status") or {}
            opts = {o.get("id"): o.get("name", "") for o in cfg.get("options", [])}
            for g in cfg.get("groups", []):
                if g.get("name", "").lower() in DONE_GROUPS:
                    done |= {opts.get(i, "").lower() for i in g.get("option_ids", [])}
            done = {d.lower() for d in done}
            options = [o.get("name", "") for o in cfg.get("options", [])]
            # option to restore when un-ticking: first option of the "to_do" group, else first non-done option
            todo_ids = [i for g in cfg.get("groups", []) if g.get("name", "").lower().replace(" ", "_") in ("to_do", "todo", "not_started")
                        for i in g.get("option_ids", [])]
            reopen = next((opts[i] for i in todo_ids if i in opts), None) or \
                next((o for o in options if o.lower() not in done), None)
        else:
            options, reopen = [], None
        return {"id": ds["id"], "name": NotionConnector._title(ds) or "Untitled", "title": title,
                "date": date, "status": status, "checkbox": check, "done": sorted(done),
                "options": options, "reopen": reopen, "tags": tags}

    async def discover(self, force: bool = False) -> list[dict[str, Any]]:
        if self._sources is not None and not force:
            return self._sources
        found: list[dict[str, Any]] = []
        cursor = None
        for _ in range(3):
            body: dict[str, Any] = {"filter": {"property": "object", "value": "data_source"}, "page_size": 50}
            if cursor:
                body["start_cursor"] = cursor
            res = await self._req("POST", "/v1/search", body)
            for ds in res.get("results", []):
                a = self._analyze(ds)
                if a:
                    found.append(a)
            if not res.get("has_more"):
                break
            cursor = res.get("next_cursor")
        self._sources = found
        return found

    # ---------- pages -> plain tasks ----------
    def _page_task(self, page: dict, src: dict) -> dict[str, Any]:
        props = page.get("properties") or {}
        title = "".join(x.get("plain_text", "") for x in (props.get(src["title"]) or {}).get("title", []))
        d = ((props.get(src["date"]) or {}).get("date") or {})
        status = None
        done = False
        if src["status"]:
            status = ((props.get(src["status"]) or {}).get("status") or {}).get("name")
            done = bool(status) and status.lower() in src["done"]
        elif src["checkbox"]:
            done = bool((props.get(src["checkbox"]) or {}).get("checkbox"))
            status = "done" if done else "open"
        habit_text = [src["name"]]
        for tn in src.get("tags", []):
            sel = props.get(tn) or {}
            if sel.get("type") == "select":
                habit_text.append((sel.get("select") or {}).get("name", ""))
            else:
                habit_text += [o.get("name", "") for o in sel.get("multi_select", [])]
        kind = "habit" if any(w in t.lower() for t in habit_text for w in HABIT_WORDS) else "task"
        return {"id": page.get("id"), "title": U.clip(title, 160), "due": d.get("start"),
                "status": status, "done": done, "source": src["name"], "url": page.get("url"), "kind": kind}

    async def tasks(self, scope: str = "today", limit: int = 30) -> list[dict[str, Any]]:
        """Open tasks only (existing behaviour)."""
        out = [t for t in await self._collect(scope) if not t["done"]]
        return out[:limit]

    async def _collect(self, scope: str = "today") -> list[dict[str, Any]]:
        """All items (open and done) dated on or before the scope end, sorted by due date."""
        today = U.now().date()
        if scope == "week":
            flt = {"date": {"on_or_before": (today + timedelta(days=7)).isoformat()}}
        else:  # today + overdue
            flt = {"date": {"on_or_before": today.isoformat()}}
        out: list[dict[str, Any]] = []
        for src in await self.discover():
            body = {"filter": {"property": src["date"], **flt}, "page_size": 50,
                    "sorts": [{"property": src["date"], "direction": "ascending"}]}
            res = await self._req("POST", f"/v1/data_sources/{src['id']}/query", body)
            for pg in res.get("results", []):
                out.append(self._page_task(pg, src))
        out.sort(key=lambda t: t["due"] or "9999")
        for t in out:
            t["overdue"] = bool(t["due"]) and t["due"][:10] < today.isoformat() and not t["done"]
        return out

    async def projects(self, limit: int = 10) -> list[dict[str, Any]]:
        res = await self._req("POST", "/v1/search", {
            "query": "Projects", "filter": {"property": "object", "value": "page"}, "page_size": 20})
        out = []
        for p in res.get("results", []):
            t = self._title(p)
            if t and any(w in t.lower() for w in PROJECT_WORDS):
                out.append({"id": p.get("id"), "title": U.clip(t, 120), "url": p.get("url")})
        return out[:limit]

    # ---------- Connector API ----------
    async def health(self) -> tuple[bool, str | None]:
        try:
            await self._req("GET", "/v1/users/me")
            return True, None
        except Exception as e:
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {"date": U.now().date().isoformat()}
        try:
            allt = await self._collect("today")
            today = U.now().date().isoformat()
            tasks = [t for t in allt if not t["done"]][:25]
            snap["tasks_today_or_overdue"] = tasks
            snap["overdue_count"] = sum(1 for t in tasks if t.get("overdue"))
            keep = [t for t in allt if not t["done"] or (t["due"] or "")[:10] == today]
            keep.sort(key=lambda t: t["kind"] != "habit")
            snap["checklist"] = [{"id": t["id"], "label": t["title"], "kind": t["kind"], "done": t["done"]}
                                 for t in keep[:30]]
        except Exception as e:
            snap["tasks_error"] = U.describe_http_error(e)
        try:
            snap["projects"] = await self.projects()
        except Exception as e:
            snap["projects_error"] = U.describe_http_error(e)
        return snap


notion = register(NotionConnector())


@tool(name="notion_search", tier=Tier.SAFE, private=False,
      description="Search the user's Notion workspace for pages by text.",
      schema={"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
              "required": ["query"]})
async def notion_search(query: str, limit: int = 10, **_: Any) -> dict[str, Any]:
    try:
        res = await notion._req("POST", "/v1/search", {"query": query, "page_size": min(int(limit), 25)})
        items = [{"id": r.get("id"), "type": r.get("object"), "title": U.clip(notion._title(r), 120),
                  "url": r.get("url")} for r in res.get("results", [])]
        return {"ok": True, "results": items}
    except Exception as e:
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="notion_get_tasks", tier=Tier.SAFE, private=False,
      description="Get open tasks from Notion: scope 'today' (today + overdue) or 'week' (next 7 days).",
      schema={"type": "object", "properties": {"scope": {"type": "string", "enum": ["today", "week"]}}})
async def notion_get_tasks(scope: str = "today", **_: Any) -> dict[str, Any]:
    try:
        return {"ok": True, "tasks": await notion.tasks(scope, 50)}
    except Exception as e:
        return {"ok": False, "error": U.describe_http_error(e)}


async def _pick_source(data_source_id: str | None) -> dict[str, Any]:
    srcs = await notion.discover()
    if data_source_id:
        for s in srcs:
            if s["id"] == data_source_id:
                return s
        raise U.ConnectorError("unknown data_source_id")
    if not srcs:
        raise U.ConnectorError("no task database found - share it with the integration")
    pref = [s for s in srcs if any(w in s["name"].lower() for w in ("task", "משימ", "todo", "to-do"))]
    return (pref or srcs)[0]


@tool(name="notion_add_task", tier=Tier.CONFIRM, private=False,
      description="Create a task in the user's Notion tasks database. due is ISO date (YYYY-MM-DD).",
      schema={"type": "object", "properties": {"title": {"type": "string"}, "due": {"type": "string"},
                                               "data_source_id": {"type": "string"}},
              "required": ["title"]},
      summary=lambda a: f"Add Notion task: {a.get('title')} (due {a.get('due') or 'unset'})")
async def notion_add_task(title: str, due: str | None = None, data_source_id: str | None = None,
                          **_: Any) -> dict[str, Any]:
    try:
        src = await _pick_source(data_source_id)
        props: dict[str, Any] = {src["title"]: {"title": [{"text": {"content": title}}]}}
        if due:
            props[src["date"]] = {"date": {"start": due}}
        res = await notion._req("POST", "/v1/pages", {
            "parent": {"type": "data_source_id", "data_source_id": src["id"]}, "properties": props})
        return {"ok": True, "id": res.get("id"), "url": res.get("url"), "source": src["name"]}
    except Exception as e:
        return {"ok": False, "error": U.describe_http_error(e)}


async def set_task_done(page_id: str, done: bool = True) -> dict[str, Any]:
    """Tick (done=True) or untick a task/habit page. Plain function: no confirmation here, the caller owns consent
    (the phone tap for the brief, or the CONFIRM-tier tool below). Never raises; returns {"ok", "done"|"error"}."""
    try:
        page = await notion._req("GET", f"/v1/pages/{page_id}")
        parent = (page.get("parent") or {}).get("data_source_id")
        src = next((s for s in await notion.discover() if s["id"] == parent), None)
        if not src:
            raise U.ConnectorError("task is not in a discovered task database")
        if src["status"]:
            if done:
                name = next((o for o in src["options"] if o.lower() == "done"), None) or \
                    next((o for o in src["options"] if o.lower() in src["done"]), None)
            else:
                name = src.get("reopen")
            if not name:
                raise U.ConnectorError("no matching status option")
            props = {src["status"]: {"status": {"name": name}}}
        else:
            props = {src["checkbox"]: {"checkbox": bool(done)}}
        await notion._req("PATCH", f"/v1/pages/{page_id}", {"properties": props})
        return {"ok": True, "done": bool(done)}
    except Exception as e:
        return {"ok": False, "error": U.describe_http_error(e)}


@tool(name="notion_set_task_done", tier=Tier.CONFIRM, private=False,
      description="Mark a Notion task or habit done (done=true) or not done (done=false). Needs the page id "
                  "from notion_get_tasks or the brief checklist.",
      schema={"type": "object", "properties": {"page_id": {"type": "string"}, "done": {"type": "boolean"}},
              "required": ["page_id"]},
      summary=lambda a: f"Mark Notion item {a.get('page_id')} as {'done' if a.get('done', True) else 'not done'}")
async def notion_set_task_done(page_id: str, done: bool = True, **_: Any) -> dict[str, Any]:
    return await set_task_done(page_id, done)


@tool(name="notion_update_task_status", tier=Tier.CONFIRM, private=False,
      description="Set a Notion task's status (status name, e.g. 'Done') or tick/untick its checkbox. "
                  "Needs the page id from notion_get_tasks.",
      schema={"type": "object", "properties": {"page_id": {"type": "string"}, "status": {"type": "string"},
                                               "done": {"type": "boolean"}},
              "required": ["page_id"]},
      summary=lambda a: f"Update Notion task {a.get('page_id')} -> {a.get('status', a.get('done'))}")
async def notion_update_task_status(page_id: str, status: str | None = None, done: bool | None = None,
                                    **_: Any) -> dict[str, Any]:
    try:
        page = await notion._req("GET", f"/v1/pages/{page_id}")
        parent = (page.get("parent") or {}).get("data_source_id")
        src = next((s for s in await notion.discover() if s["id"] == parent), None)
        if not src:
            raise U.ConnectorError("task is not in a discovered task database")
        if src["status"]:
            name = status or ("Done" if done else None)
            if not name:
                raise U.ConnectorError("give a status name")
            if src["options"] and name not in src["options"]:
                ci = {o.lower(): o for o in src["options"]}
                if name.lower() not in ci:
                    raise U.ConnectorError(f"status must be one of {src['options']}")
                name = ci[name.lower()]
            props = {src["status"]: {"status": {"name": name}}}
        else:
            props = {src["checkbox"]: {"checkbox": bool(done if done is not None else True)}}
        await notion._req("PATCH", f"/v1/pages/{page_id}", {"properties": props})
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": U.describe_http_error(e)}
