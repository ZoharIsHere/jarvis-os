"""Phone -> PC `brief.check {item_id, done}`: the phone tap is the confirmation; the write is audited."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

from core.briefing import store
from core.memory.db import Database

log = logging.getLogger("jarvis.briefing.checks")
ITEM_RE = re.compile(r"^notion:([0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12})$")
SetDone = Callable[[str, bool], Awaitable[dict[str, Any]]]


async def _notion_set_done(page_id: str, done: bool) -> dict[str, Any]:
    from core.connectors.notion import set_task_done
    return await set_task_done(page_id, done)


def _audit(db: Database, outcome: str, item_id: Any, done: Any, detail: str | None = None, caller: str = "phone") -> None:
    try:
        db.audit("brief.check", outcome, tier="safe", caller=caller,
                 args=json.dumps({"item_id": str(item_id)[:80], "done": done}), provenance=f"{caller}-tap", detail=detail)
    except Exception:  # noqa: BLE001
        log.exception("audit write failed")


async def handle_check(db: Database, data: dict[str, Any], *, set_done: SetDone | None = None,
                       caller: str = "phone") -> dict[str, Any]:
    item_id, done = data.get("item_id"), data.get("done")
    if not isinstance(item_id, str) or not isinstance(done, bool):
        _audit(db, "invalid_args", item_id, done, caller=caller)
        return {"ok": False, "error": "invalid brief.check"}
    m = ITEM_RE.match(item_id)
    if not m:
        _audit(db, "unsupported_item", item_id, done, caller=caller)
        return {"ok": False, "error": "unsupported item"}
    latest = store.latest_row(db)
    ids = {c.get("id") for c in (latest[2].get("checklist") or [])} if latest else set()
    if item_id not in ids:  # only items we actually showed can be written
        _audit(db, "refused_unknown_item", item_id, done, caller=caller)
        return {"ok": False, "error": "item is not in the current brief"}
    res = await (set_done or _notion_set_done)(m.group(1), done)
    if not res.get("ok"):
        _audit(db, "error", item_id, done, str(res.get("error"))[:200], caller=caller)
        return {"ok": False, "error": res.get("error", "failed")}
    brief = latest[2]
    for c in brief.get("checklist") or []:
        if c.get("id") == item_id:
            c["done"] = done
    store.save(db, brief)
    _audit(db, "ok", item_id, done, caller=caller)
    return {"ok": True}
