import os
import sys
from pathlib import Path

os.environ["JARVIS_TEST_SECRETS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest  # noqa: E402

from core.app.bus import Bus  # noqa: E402
from core.connectors.base import CONNECTORS  # noqa: E402
from core.memory.db import Database  # noqa: E402
from core.tools.registry import REGISTRY  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    for k in [k for k in os.environ if k.startswith("JARVIS_SECRET_")]:
        monkeypatch.delenv(k)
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
