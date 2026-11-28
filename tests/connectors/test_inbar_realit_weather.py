import httpx, pytest, respx
from core.connectors import _util as U
from core.connectors.inbar import inbar, parse_table, CONFIG as IC
from core.connectors.realit import realit
from core.connectors.weather import weather, weather_now

FORM = '<form action="/login" method="post"><input type="hidden" name="tok" value="t"><input type="text" name="u"><input type="password" name="p"></form>'
GRADES = '<a>logout</a><table><tr><th>קורס</th><th>ציון</th></tr><tr><td>אלגברה</td><td>90</td></tr></table>'

@respx.mock
async def test_inbar_login_and_grades():
    b = IC["base"]
    respx.get(b + "/").mock(return_value=httpx.Response(200, text=FORM))
    respx.post(b + "/login").mock(return_value=httpx.Response(200, text="<a>logout</a>", headers={"set-cookie": "sid=1"}))
    respx.get(b + IC["pages"]["grades"]).mock(return_value=httpx.Response(200, text=GRADES))
    respx.get(b + IC["pages"]["timetable"]).mock(return_value=httpx.Response(500))
    await inbar.login(username="u", password="p")
    snap = await inbar.snapshot()
    assert snap["grades"] == [{"course": "אלגברה", "grade": "90", "semester": None}]
    assert "timetable_error" in snap

def _chromium_available() -> bool:
    try:
        import os
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return os.path.exists(pw.chromium.executable_path)
    except Exception:
        return False


@pytest.mark.skipif(not _chromium_available(),
                    reason="Inbar login falls back to Playwright Chromium, which is not installed here "
                           "(CI runs `playwright install chromium`)")
@respx.mock
async def test_inbar_failure():
    b = IC["base"]
    respx.get(b + "/").mock(return_value=httpx.Response(200, text="<html>no form</html>"))
    with pytest.raises(U.ConnectorError):
        await inbar.login(username="u", password="p")
    assert (await inbar.health())[0] is False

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
