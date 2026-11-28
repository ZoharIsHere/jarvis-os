import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["JARVIS_TEST_SECRETS"] = "1"

from core.app.bus import Bus  # noqa: E402
from core.connectors.base import CONNECTORS  # noqa: E402
from core.memory.db import Database  # noqa: E402
from core.tools.registry import REGISTRY  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """Per-test data dir, secrets, tool registry and connector registry."""
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    for k in [k for k in os.environ if k.startswith("JARVIS_SECRET_")]:
        monkeypatch.delenv(k)
    import core.tools.builtin  # noqa: F401  (ensure built-ins are registered)
    tools, conns = dict(REGISTRY), dict(CONNECTORS)
    yield
    REGISTRY.clear(); REGISTRY.update(tools)
    CONNECTORS.clear(); CONNECTORS.update(conns)


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "jarvis.db")
    yield d
    d.close()


@pytest.fixture
def bus():
    return Bus()


class Recorder:
    """Collects (type, data) for bus events of the given types (or all with no args)."""

    def __init__(self, bus: Bus, *types: str) -> None:
        self.events: list[tuple[str, dict]] = []
        if not types:
            bus.subscribe("*", self._all)
        for t in types:
            bus.subscribe(t, self._typed(t))

    def _typed(self, t):
        async def h(data):
            self.events.append((t, data))
        return h

    async def _all(self, ev):
        self.events.append((ev["type"], ev["data"]))

    def of(self, t):
        return [d for et, d in self.events if et == t]


def ndjson(*objs) -> bytes:
    import json
    return ("\n".join(json.dumps(o) for o in objs) + "\n").encode()


def ollama_reply(text="", tool_calls=None) -> bytes:
    msg = {"role": "assistant", "content": text}
    if tool_calls:
        msg["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in tool_calls]
    return ndjson({"message": msg, "done": True})


def gemini_sse(*parts_lists) -> bytes:
    import json
    out = ""
    for parts in parts_lists:
        out += "data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": parts}}]}) + "\n\n"
    return out.encode()
