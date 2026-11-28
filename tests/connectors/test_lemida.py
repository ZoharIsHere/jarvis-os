import httpx, pytest, respx
from tests.connectors.conftest import set_s
from core.connectors import _util as U
from core.connectors.lemida import lemida, lemida_deadlines, lemida_grades
from core.security.secrets import get_secret

B = "https://lemida.biu.ac.il"

@respx.mock
async def test_login_and_snapshot(monkeypatch):
    respx.post(f"{B}/login/token.php").mock(return_value=httpx.Response(200, json={"token": "tok123"}))
    await lemida.login(username="u", password="p")
    assert get_secret("LEMIDA_TOKEN") == "tok123"
    def ws(req):
        body = req.content.decode()
        if "get_site_info" in body: return httpx.Response(200, json={"userid": 7})
        if "users_courses" in body: return httpx.Response(200, json=[{"id": 1, "fullname": "אלגברה", "shortname": "alg"}])
        if "timesort" in body: return httpx.Response(200, json={"events": [{"name": "תרגיל 3", "timesort": 1900000000, "course": {"fullname": "אלגברה"}}]})
        return httpx.Response(200, json={"grades": [{"courseid": 1, "grade": "88.00", "rawgrade": "88.0"}]})
    respx.post(f"{B}/webservice/rest/server.php").mock(side_effect=ws)
    snap = await lemida.snapshot()
    assert snap["courses"][0]["name"] == "אלגברה" and snap["deadlines"][0]["name"] == "תרגיל 3"
    assert snap["grades"][0]["grade"] == 88.0
    assert (await lemida_deadlines())["ok"] and (await lemida_grades())["ok"]

@respx.mock
async def test_sso_disabled_and_bad_token(monkeypatch):
    respx.post(f"{B}/login/token.php").mock(return_value=httpx.Response(200, json={"error": "Web services must be enabled", "errorcode": "enablewsdescription"}))
    with pytest.raises(U.ConnectorError, match="Security keys"):
        await lemida.login(username="u", password="p")
    lemida._userid = None
    set_s(monkeypatch, "LEMIDA_TOKEN_PASTE", "bad")
    respx.post(f"{B}/webservice/rest/server.php").mock(return_value=httpx.Response(200, json={"exception": "x", "errorcode": "invalidtoken", "message": "bad"}))
    ok, err = await lemida.health()
    assert not ok and "expired" in err
