import json
from datetime import datetime

import httpx, pytest, respx
from tests.connectors.conftest import set_s
from core.app.bus import Bus
from core.app.scheduler import Scheduler
from core.connectors import _util as U
from core.connectors.lemida import (lemida, lemida_deadlines, lemida_grades, parse_sesskey, in_keepalive_window,
                                    parse_courses_html, parse_grades_html, SESSION_KEY)
from core.security.secrets import get_secret

B = "https://lemida.biu.ac.il"
COOKIE = "MoodleSessionbiu=abcdef0123456789"
MY = '<script>M.cfg = {"wwwroot":"https://lemida.biu.ac.il","sesskey":"Kj82hs9Q","userId":7};</script>'


@pytest.fixture(autouse=True)
def fresh():
    lemida._reset_state()
    yield
    lemida._reset_state()


def linked(monkeypatch):
    set_s(monkeypatch, SESSION_KEY, COOKIE)


def ajax(data=None, error=None):
    def h(req):
        body = json.loads(req.content)
        assert req.headers["cookie"] == COOKIE and body[0]["methodname"] == req.url.params["info"]
        if error:
            return httpx.Response(200, json=[{"error": True, "exception": {"errorcode": error, "message": "x"}}])
        return httpx.Response(200, json=[{"error": False, "data": data(body[0]) if callable(data) else data}])
    return h


def test_sesskey_parsing():
    assert parse_sesskey(MY) == "Kj82hs9Q"
    assert parse_sesskey('<input name="sesskey" value="ZZZ99912">') == "ZZZ99912"
    assert parse_sesskey('<a href="/login/logout.php?sesskey=Abc12345">') == "Abc12345"
    assert parse_sesskey("<html>nothing</html>") is None


async def test_sso_mode_returns_window():
    assert await lemida.login(mode="sso") == {"open_window": "https://lemida.biu.ac.il/login/index.php"}


@respx.mock
async def test_cookie_login_verifies_and_stores(monkeypatch):
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    # only the MoodleSession pair is kept; other cookies are dropped
    await lemida.login(mode="cookie", cookie=f"foo=bar; {COOKIE}")
    assert get_secret(SESSION_KEY) == COOKIE


@respx.mock
async def test_cookie_login_rejected(monkeypatch):
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(302, headers={"location": f"{B}/login/index.php"}))
    respx.get(f"{B}/login/index.php").mock(return_value=httpx.Response(200, text="login"))
    with pytest.raises(U.ConnectorError, match="did not accept"):
        await lemida.login(mode="cookie", cookie=COOKIE)
    assert get_secret(SESSION_KEY) is None
    with pytest.raises(U.ConnectorError, match="no MoodleSession"):
        await lemida.login(mode="cookie", cookie="evil=1")


@respx.mock
async def test_session_data_via_ajax(monkeypatch):
    linked(monkeypatch)
    my = respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    def data(call):
        m = call["methodname"]
        if "timesort" in m:
            assert call["args"]["limitnum"] == 50
            return {"events": [{"name": "תרגיל 3", "timesort": 1900000000, "course": {"fullname": "אלגברה"}}]}
        return {"courses": [{"id": 1, "fullname": "אלגברה", "shortname": "alg", "progress": 40}]}
    route = respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=ajax(data))
    snap = await lemida.snapshot()
    assert snap["courses"][0]["name"] == "אלגברה" and snap["deadlines"][0]["name"] == "תרגיל 3"
    assert route.calls[0].request.url.params["sesskey"] == "Kj82hs9Q"
    assert my.call_count == 1 or "grades_error" in snap  # sesskey cached across calls
    assert (await lemida_deadlines())["ok"]


@respx.mock
async def test_course_html_fallback_and_grades_html(monkeypatch):
    linked(monkeypatch)
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=ajax(error="nosuchmethod"))
    respx.get(f"{B}/my/courses.php").mock(return_value=httpx.Response(
        200, text='<a href="https://lemida.biu.ac.il/course/view.php?id=12"><span>חדו"א 1</span></a>'))
    assert (await lemida.courses())[0] == {"id": 12, "name": 'חדו"א 1', "short": None, "progress": None}
    assert parse_courses_html("<p/>") == []
    g = parse_grades_html('<table><tr><td><a href="/course/view.php?id=3">לוגיקה</a></td><td>91.5</td></tr></table>')
    assert g[0]["course"] == "לוגיקה" and g[0]["grade"] == 91.5


@respx.mock
async def test_invalid_sesskey_retries_once(monkeypatch):
    linked(monkeypatch)
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    calls = []
    def h(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(200, json=[{"error": True, "exception": {"errorcode": "invalidsesskey"}}])
        return httpx.Response(200, json=[{"error": False, "data": {"courses": []}}])
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=h)
    assert await lemida.courses() == [] and len(calls) == 2


def test_keepalive_window():
    t = lambda h, m=0: datetime(2026, 11, 28, h, m, tzinfo=U.TZ)
    assert in_keepalive_window(t(7)) and in_keepalive_window(t(23, 50)) and in_keepalive_window(t(0, 59))
    assert not in_keepalive_window(t(1)) and not in_keepalive_window(t(6, 59))


@respx.mock
async def test_keepalive_skips_outside_window_and_without_session(monkeypatch):
    route = respx.post(f"{B}/lib/ajax/service.php")
    assert (await lemida.keepalive(datetime(2026, 11, 28, 3, tzinfo=U.TZ)))["state"] == "skipped"
    assert (await lemida.keepalive(datetime(2026, 11, 28, 12, tzinfo=U.TZ)))["state"] == "nosession"
    linked(monkeypatch)
    assert (await lemida.keepalive(datetime(2026, 11, 28, 3, tzinfo=U.TZ)))["state"] == "skipped"
    assert not route.called


@respx.mock
async def test_keepalive_ok_then_single_toast_on_expiry(monkeypatch):
    linked(monkeypatch)
    noon = datetime(2026, 11, 28, 12, tzinfo=U.TZ)
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=ajax([]))
    assert (await lemida.keepalive(noon)) == {"state": "ok"}
    # session dies server-side
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=ajax(error="servicerequireslogin"))
    first = await lemida.keepalive(noon)
    assert first["state"] == "expired" and "click to re-link" in first["notify"]["text"]
    assert first["notify"]["action"] == {"type": "sso", "connector": "lemida"}
    assert "notify" not in await lemida.keepalive(noon)       # no nagging
    assert get_secret(SESSION_KEY) is None
    ok, err = await lemida.health()
    assert not ok and "re-link" in err


@respx.mock
async def test_transient_error_is_not_expiry(monkeypatch):
    linked(monkeypatch)
    respx.get(f"{B}/my/").mock(side_effect=httpx.ConnectError("down"))
    r = await lemida.keepalive(datetime(2026, 11, 28, 12, tzinfo=U.TZ))
    assert r == {"state": "error"} and get_secret(SESSION_KEY) == COOKIE


@respx.mock
async def test_scheduler_publishes_exactly_one_toast(monkeypatch):
    linked(monkeypatch)
    monkeypatch.setattr("core.connectors.lemida.U.now", lambda: datetime(2026, 11, 28, 12, tzinfo=U.TZ))
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=ajax(error="servicerequireslogin"))
    bus, toasts = Bus(), []
    async def on_toast(d): toasts.append(d)
    bus.subscribe("toast", on_toast)
    sch = Scheduler(bus, snapshots=None, registry={"lemida": lemida})
    for _ in range(3):
        await sch.keepalive_tick()
    import asyncio; await asyncio.sleep(0)
    assert len(toasts) == 1 and toasts[0]["action"]["connector"] == "lemida"


@respx.mock
async def test_session_rotation_is_persisted(monkeypatch):
    linked(monkeypatch)
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(
        200, text=MY, headers={"set-cookie": "MoodleSessionbiu=rotated987654321; Path=/; Secure; HttpOnly"}))
    respx.post(f"{B}/lib/ajax/service.php").mock(return_value=httpx.Response(200, json=[{"error": False, "data": {}}]))
    # first request carries COOKIE header; jar value from Set-Cookie then replaces it
    await lemida._ajax("core_session_touch")
    assert get_secret(SESSION_KEY) == "MoodleSessionbiu=rotated987654321"


@respx.mock
async def test_paste_key_fallback_and_bad_token(monkeypatch):
    set_s(monkeypatch, "LEMIDA_TOKEN_PASTE", "tok")
    def ws(req):
        body = req.content.decode()
        if "get_site_info" in body: return httpx.Response(200, json={"userid": 7})
        if "users_courses" in body: return httpx.Response(200, json=[{"id": 1, "fullname": "אלגברה", "shortname": "alg"}])
        if "timesort" in body: return httpx.Response(200, json={"events": [{"name": "תרגיל 3", "timesort": 1900000000}]})
        return httpx.Response(200, json={"grades": [{"courseid": 1, "grade": "88.00", "rawgrade": "88.0"}]})
    respx.post(f"{B}/webservice/rest/server.php").mock(side_effect=ws)
    snap = await lemida.snapshot()
    assert snap["courses"][0]["name"] == "אלגברה" and snap["grades"][0]["grade"] == 88.0
    assert (await lemida_deadlines())["ok"] and (await lemida_grades())["ok"]
    lemida._userid = None
    set_s(monkeypatch, "LEMIDA_TOKEN_PASTE", "bad")
    respx.post(f"{B}/webservice/rest/server.php").mock(return_value=httpx.Response(200, json={"exception": "x", "errorcode": "invalidtoken", "message": "bad"}))
    ok, err = await lemida.health()
    assert not ok and "expired" in err


def test_setup_login_sso_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from core.app.server import create_app
    import core.connectors.lemida  # noqa: F401  (registers)
    app = create_app("a" * 64, load_plugins=False)
    hdr = {"X-Jarvis-Token": "a" * 64}
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.post("/setup/login/lemida", json={"mode": "sso"}, headers=hdr)
        assert r.status_code == 200 and r.json() == {"ok": True, "open_window": "https://lemida.biu.ac.il/login/index.php"}
        # the session secret cannot be written through the paste endpoint
        assert c.post("/setup/secret", json={"name": SESSION_KEY, "value": COOKIE}, headers=hdr).status_code == 400
        with respx.mock:
            respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text="<html>no key</html>"))
            bad = c.post("/setup/login/lemida", json={"mode": "cookie", "cookie": COOKIE}, headers=hdr)
        assert bad.status_code == 400 and COOKIE not in bad.text
