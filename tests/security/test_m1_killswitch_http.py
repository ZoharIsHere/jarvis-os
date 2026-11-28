"""M1: the kill switch works over authenticated HTTP (the Rust shell uses it), independent of the websocket."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.app.server import create_app

TOKEN = "a" * 64
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def client(db, bus):
    with TestClient(create_app(TOKEN, db=db, bus=bus, load_plugins=False), base_url="http://127.0.0.1") as c:
        yield c


def test_post_settings_requires_token(client, db):
    assert client.post("/settings", json={"armed": False}).status_code == 401
    assert client.post("/settings", json={"armed": False}, headers={"X-Jarvis-Token": "b" * 64}).status_code == 401
    assert db.get_setting("armed") is True


def test_post_settings_disarms_without_any_websocket(client, db):
    r = client.post("/settings", json={"armed": False}, headers={"X-Jarvis-Token": TOKEN})
    assert r.status_code == 200 and r.json()["armed"] is False
    assert db.get_setting("armed") is False and db.get_setting("hands_enabled") is False
    assert db.get_setting("gauntlet_armed") is False
    r = client.post("/settings", json={"armed": True}, headers={"X-Jarvis-Token": TOKEN})
    assert r.json()["armed"] is True


def test_rust_shell_does_the_kill_switch_itself():
    lib = (ROOT / "desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    assert 'emit("hotkey", "disarm")' not in lib and 'emit("tray", "toggle-arm")' not in lib
    assert "set_armed_http(app, false)" in lib and '"/settings"' in lib and "kill-switch" in lib
    ts = (ROOT / "desktop/src/main.ts").read_text(encoding="utf-8")
    assert "kill-switch" in ts and "FAILED" in ts and 'toast("error"' in ts
