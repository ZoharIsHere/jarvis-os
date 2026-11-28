"""Per-call context shared between the agent and tools (no globals that leak across turns)."""
from __future__ import annotations

from contextvars import ContextVar

# True while the agent executes a tool for a turn that has touched private data.
TURN_PRIVATE: ContextVar[bool] = ContextVar("jarvis_turn_private", default=False)
