import httpx, pytest, respx
from core.connectors import _util as U
from core.connectors.inbar import inbar, parse_table, CONFIG as IC
from core.connectors.realit import realit
from core.connectors.weather import weather, weather_now

GRADES = '<table><tr><th>קורס</th><th>ציון</th></tr><tr><td>אלגברה</td><td>90</td></tr></table>'
HOME = "<html>main</html>"


def test_sso_spec_and_cookie_parsing():
    from core.connectors.inbar import parse_cookie_header
    assert inbar.secrets[0].kind == "sso"
    assert parse_cookie_header("ASP.NET_SessionId=abc; .ASPXAUTH=xyz; junk") == {"ASP.NET_SessionId": "abc", ".ASPXAUTH": "xyz"}


async def test_sso_mode_returns_login_window():
    r = await inbar.login(mode="sso")
    assert r == {"open_window": "https://inbar.biu.ac.il/Live/Login.aspx?ReturnUrl=/Live/main.aspx"}


@respx.mock
async def test_inbar_cookie_login_and_grades():
    b = IC["base"]
    respx.get(b + IC["home_path"]).mock(return_value=httpx.Response(200, text=HOME))
    respx.get(b + IC["pages"]["grades"]).mock(return_value=httpx.Response(200, text=GRADES))
    respx.get(b + IC["pages"]["timetable"]).mock(return_value=httpx.Response(500))
    await inbar.login(mode="cookie", cookie="ASP.NET_SessionId=s1; .ASPXAUTH=a1")
    snap = await inbar.snapshot()
    assert snap["grades"] == [{"course": "אלגברה", "grade": "90", "semester": None}]
    assert "timetable_error" in snap
    assert (await inbar.health())[0] is True


@respx.mock
async def test_inbar_rejected_or_expired_session():
    b = IC["base"]
    # the portal bounces an invalid session to Login.aspx
    respx.get(b + IC["home_path"]).mock(return_value=httpx.Response(
        302, headers={"location": b + "/Live/Login.aspx?ReturnUrl=%2fLive%2fmain.aspx"}))
    respx.get(b + "/Live/Login.aspx").mock(return_value=httpx.Response(200, text="login"))
    with pytest.raises(U.ConnectorError):
        await inbar.login(mode="cookie", cookie="ASP.NET_SessionId=bad")
    with pytest.raises(U.ConnectorError):
        await inbar.login(mode="password", username="id", password="p")  # credentials never accepted


async def test_keepalive_quiet_hours_and_unlinked():
    from datetime import datetime
    assert (await inbar.keepalive(datetime(2026, 11, 28, 3, 0)))["skipped"] is True


@respx.mock
async def test_realit():
    html = '<article><h2><a href="/n/1">הודעה חשובה</a></h2><time>2026-11-20</time></article>'
    respx.get("https://www.realit.org.il/").mock(return_value=httpx.Response(200, text=html))
    snap = await realit.snapshot()
    assert snap["announcements"][0]["title"] == "הודעה חשובה" and snap["announcements"][0]["url"].endswith("/n/1")
    respx.get("https://www.realit.org.il/").mock(return_value=httpx.Response(503))
    s2 = await realit.snapshot()
    assert s2["announcements"] == [] and "503" in s2["error"]

@respx.mock
async def test_weather():
    respx.get("https://api.open-meteo.com/v1/forecast").mock(return_value=httpx.Response(200, json={
        "current": {"temperature_2m": 22, "weather_code": 0},
        "daily": {"time": ["2026-11-28"], "temperature_2m_max": [25], "temperature_2m_min": [17],
                  "precipitation_probability_max": [10], "weather_code": [1]}}))
    r = await weather_now()
    assert r["ok"] and r["now"]["sky"] == "clear" and r["days"][0]["max_c"] == 25
    respx.get("https://api.open-meteo.com/v1/forecast").mock(return_value=httpx.Response(500))
    assert not (await weather_now())["ok"]
    assert (await weather.health())[0] is False

def test_parse_table_empty():
    assert parse_table("<p>x</p>", {"a": ["a"]}) == []


@respx.mock
async def test_inbar_uses_same_browser_identity_as_signin_window():
    import re
    from pathlib import Path
    b = IC["base"]
    route = respx.get(b + IC["home_path"]).mock(return_value=httpx.Response(200, text=HOME))
    await inbar.login(mode="cookie", cookie="ASP.NET_SessionId=s1")
    assert route.calls.last.request.headers["user-agent"] == U.BROWSER_USER_AGENT
    rust = Path(__file__).resolve().parents[2].joinpath("desktop/src-tauri/src/lib.rs").read_text()
    assert re.search(r'SSO_USER_AGENT: &str = "([^"]+)"', rust).group(1) == U.BROWSER_USER_AGENT


@respx.mock
async def test_inbar_rejection_message_names_cookies_not_values():
    b = IC["base"]
    respx.get(b + IC["home_path"]).mock(return_value=httpx.Response(
        302, headers={"location": b + "/Live/Login.aspx"}))
    respx.get(b + "/Live/Login.aspx").mock(return_value=httpx.Response(200, text="login"))
    with pytest.raises(U.ConnectorError) as e:
        await inbar.login(mode="cookie", cookie="ASP.NET_SessionId=SECRETVALUE; TS0116005e=x9")
    assert "ASP.NET_SessionId" in str(e.value) and "SECRETVALUE" not in str(e.value)
