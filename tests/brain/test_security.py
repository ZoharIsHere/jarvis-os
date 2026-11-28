import logging

import pytest
from fastapi.testclient import TestClient

from core.app.server import create_app
from core.connectors.base import CONNECTORS, Connector, SecretSpec
from core.security import secrets as store
from core.security.redact import RedactingFilter, redact

pytestmark = pytest.mark.asyncio
TOKEN = "c" * 64
H = {"X-Jarvis-Token": TOKEN}


@pytest.mark.parametrize("raw,needle", [
    ("token ntn_abcdefghijklmnop1234", "ntn_abcdefghijklmnop1234"),
    ("key=AIzaSyA1234567890abcdefghijklmnop", "AIzaSyA1234567890abcdefghijklmnop"),
    ("gsk_abcdefghijklmnop1234567", "gsk_abcdefghijklmnop1234567"),
    ("Authorization: Bearer abcdefghijklmnop.qrstuv", "abcdefghijklmnop.qrstuv"),
    ("password=hunter2hunter2", "hunter2hunter2"),
    ('{"password": "s3cr3tpass"}', "s3cr3tpass"),
    ("X-Jarvis-Token: " + "ab" * 32, "ab" * 32),
    ("https://x.test/v1?key=SUPERSECRETVALUE&alt=sse", "SUPERSECRETVALUE"),
])
async def test_redaction_patterns(raw, needle):
    assert needle not in redact(raw)


async def test_redaction_keeps_normal_text():
    assert redact("sleep score 81, next class at 10:00") == "sleep score 81, next class at 10:00"


async def test_log_filter_scrubs_message_and_args(caplog):
    logger = logging.getLogger("jarvis.test.redact")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO, logger="jarvis.test.redact"):
        logger.info("calling with %s", "gsk_abcdefghijklmnop1234567")
        try:
            raise RuntimeError("password=topsecretvalue")
        except RuntimeError:
            logger.exception("failed")
    assert "gsk_abcdefghijklmnop1234567" not in caplog.text
    assert "topsecretvalue" not in caplog.text


@pytest.fixture
def client(db, bus):
    app = create_app(TOKEN, db=db, bus=bus, load_plugins=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


async def test_secret_is_stored_never_echoed(client):
    r = client.post("/setup/secret", headers=H, json={"name": "GEMINI_API_KEY", "value": "AIzaSECRETVALUE123456789012"})
    assert r.json() == {"ok": True} and "AIza" not in r.text
    assert store.get_secret("GEMINI_API_KEY") == "AIzaSECRETVALUE123456789012"
    st = client.get("/setup/status", headers=H)
    assert "AIzaSECRET" not in st.text
    row = next(s for s in st.json()["secrets"] if s["name"] == "GEMINI_API_KEY")
    assert row["set"] is True and row["required"] is False and row["help_url"].startswith("https://")


async def test_unknown_secret_name_rejected(client):
    r = client.post("/setup/secret", headers=H, json={"name": "PATH", "value": "x"})
    assert r.status_code == 400


async def test_validation_error_does_not_echo_input(client):
    r = client.post("/setup/secret", headers=H, json={"name": "GEMINI_API_KEY", "value": ["AIzaLEAKME" * 3]})
    assert r.status_code == 422 and "LEAKME" not in r.text


class LoginConn(Connector):
    id, name, private = "school", "School", True
    secrets = [SecretSpec("SCHOOL_TOKEN", "School", "https://x", kind="login")]

    async def login(self, **f):
        raise PermissionError(f"bad credentials for {f['username']} / {f['password']}")

    async def health(self):
        return False, "not logged in"

    async def snapshot(self):
        return {}


async def test_login_error_scrubs_submitted_password(client):
    CONNECTORS["school"] = LoginConn()
    r = client.post("/setup/login/school", headers=H, json={"username": "zohar", "password": "pw-very-secret"})
    assert r.status_code == 400 and "pw-very-secret" not in r.text
    assert client.post("/setup/login/nope", headers=H, json={}).status_code == 404


async def test_ws_ignores_forged_settings_and_bad_json(client, db):
    with client.websocket_connect("ws://127.0.0.1/ws") as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        ws.receive_json()
        ws.send_text("not json")
        ws.send_json({"type": "settings.set", "data": {"key": "Bad Key!", "value": 1}})
        ws.send_json({"type": "settings.set", "data": {"key": "local_model", "value": "llama3.2:3b"}})
        for _ in range(3):
            if ws.receive_json()["type"] == "settings.changed":
                break
    assert db.get_setting("local_model") == "llama3.2:3b" and db.get_setting("Bad Key!") is None
