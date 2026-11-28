"""In-process async event bus. API is frozen by CONTRACT.md §3."""
from __future__ import annotations
import asyncio
from collections import defaultdict
from typing import Any, Awaitable, Callable

Handler = Callable[[dict[str, Any]], Awaitable[None]]


class Bus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, type_: str, handler: Handler) -> None:
        """Subscribe to an event type. Use '*' to receive every event (handler gets {'type','data'})."""
        self._subs[type_].append(handler)

    async def publish(self, type_: str, data: dict[str, Any] | None = None) -> None:
        data = data or {}
        for h in list(self._subs.get(type_, [])):
            asyncio.create_task(h(data))
        for h in list(self._subs.get("*", [])):
            asyncio.create_task(h({"type": type_, "data": data}))


bus = Bus()
