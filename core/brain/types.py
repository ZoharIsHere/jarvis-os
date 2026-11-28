"""Shared brain datatypes. Messages use a provider-neutral OpenAI-like shape."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str = ""


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    backend: str = ""  # local | cloud | groq


DeltaFn = Callable[[str], Awaitable[None]]


class BrainUnavailable(RuntimeError):
    """No permitted backend could serve the request."""


# message: {"role": "system|user|assistant|tool", "content": str,
#           "tool_calls": [ToolCall]  (assistant), "name": str, "tool_call_id": str (tool)}
Message = dict[str, Any]
