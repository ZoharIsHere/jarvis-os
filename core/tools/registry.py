"""Tool registry. Decorator API is frozen by CONTRACT.md §6; BRAIN agent may extend internals."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable


class Tier(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


@dataclass
class ToolSpec:
    name: str
    tier: Tier
    description: str
    schema: dict[str, Any]
    private: bool
    fn: Callable[..., Awaitable[dict[str, Any]]]
    summary: Callable[[dict[str, Any]], str] | None = None  # human summary for confirm prompts
    tags: list[str] = field(default_factory=list)
    # optional dynamic escalation: (args, get_setting) -> reason string when a SAFE call must be confirmed
    confirm_if: Callable[[dict[str, Any], Callable[..., Any]], str | None] | None = None


REGISTRY: dict[str, ToolSpec] = {}


def tool(*, name: str, tier: Tier, description: str, schema: dict[str, Any] | None = None,
         private: bool = False, summary: Callable[[dict[str, Any]], str] | None = None,
         tags: list[str] | None = None,
         confirm_if: Callable[[dict[str, Any], Callable[..., Any]], str | None] | None = None):
    def deco(fn):
        if name in REGISTRY:
            raise ValueError(f"duplicate tool {name}")
        REGISTRY[name] = ToolSpec(name, tier, description,
                                  schema or {"type": "object", "properties": {}},
                                  private, fn, summary, tags or [], confirm_if)
        return fn
    return deco
