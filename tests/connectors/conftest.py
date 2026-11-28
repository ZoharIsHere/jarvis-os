import os
import pytest

os.environ["JARVIS_TEST_SECRETS"] = "1"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_TEST_SECRETS", "1")
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    for k in list(os.environ):
        if k.startswith("JARVIS_SECRET_"):
            monkeypatch.delenv(k)
    yield


def set_s(monkeypatch, name, value):
    monkeypatch.setenv(f"JARVIS_SECRET_{name}", value)
