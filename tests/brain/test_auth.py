import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from core.app.server import create_app

pytestmark = pytest.mark.asyncio
TOKEN = "a" * 64


@pytest.fixture
def client(db, bus):
    app = create_app(TOKEN, db=db, bus=bus, load_plugins=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


@pytest.mark.parametrize("path", ["/health", "/setup/status"])
async def test_rest_requires_token(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-Jarvis-Token": "b" * 64}).status_code == 401
    assert client.get(path, headers={"X-Jarvis-Token": TOKEN}).status_code == 200


async def test_post_endpoints_require_token(client):
    assert client.post("/chat", json={"text": "hi"}).status_code == 401
    assert client.post("/setup/secret", json={"name": "GEMINI_API_KEY", "value": "x"}).status_code == 401
    assert client.post("/setup/login/x", json={}).status_code == 401


async def test_foreign_host_header_rejected(client):
    r = client.get("/health", headers={"X-Jarvis-Token": TOKEN, "Host": "evil.example.com"})
    assert r.status_code == 400


async def test_ws_wrong_token_closed(client):
    with client.websocket_connect("ws://127.0.0.1/ws") as ws:
        ws.send_json({"type": "auth", "token": "nope"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


async def test_ws_no_auth_message_closed(client):
    with client.websocket_connect("ws://127.0.0.1/ws") as ws:
        ws.send_json({"type": "user.say", "data": {"text": "hello"}})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


async def test_ws_auth_ok_and_settings_roundtrip(client, db):
    with client.websocket_connect("ws://127.0.0.1/ws") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        assert ws.receive_json() == {"type": "state", "data": {"value": "idle"}}
        ws.send_json({"type": "settings.set", "data": {"key": "armed", "value": False}})
        seen = []
        for _ in range(3):
            seen.append(ws.receive_json())
            if seen[-1]["type"] == "settings.changed":
                break
        assert any(m["type"] == "settings.changed" and m["data"]["key"] == "armed" for m in seen)
    assert db.get_setting("armed") is False


async def test_chat_endpoint_publishes_user_say(db, bus):
    from tests.brain.conftest import Recorder
    rec = Recorder(bus, "user.say")
    app = create_app(TOKEN, db=db, bus=bus, load_plugins=False)
    # stop the real agent from answering; we only want to observe the event
    with TestClient(app, base_url="http://127.0.0.1") as c:
        app.state.core.agent.detach()
        r = c.post("/chat", json={"text": "status report", "source": "voice"}, headers={"X-Jarvis-Token": TOKEN})
        assert r.json() == {"ok": True}
    import asyncio
    await asyncio.sleep(0.05)
    assert rec.of("user.say") == [{"text": "status report", "source": "voice"}]
