"""REST routes for the brief; mounted behind the token check by core.app.server."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from core.briefing import service, store

router = APIRouter()


def _svc() -> service.BriefService:
    svc = service.get_service()
    if svc is None:
        raise HTTPException(status_code=503, detail="brief service not ready")
    return svc


@router.get("/brief/latest")
async def brief_latest() -> dict[str, Any]:
    b = store.latest(_svc().db)
    if b is None:
        raise HTTPException(status_code=404, detail="no brief yet")
    return b


@router.post("/brief/rebuild")
async def brief_rebuild() -> dict[str, Any]:
    started = _svc().rebuild_in_background()
    return {"ok": True, "started": started, "running": not started}
