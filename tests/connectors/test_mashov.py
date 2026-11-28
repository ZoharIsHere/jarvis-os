import httpx, pytest, respx
from core.connectors import _util as U
from core.connectors.mashov import mashov, mashov_today, mashov_grades

B = "https://web.mashov.info"

@respx.mock
async def test_mashov_flow():
    respx.post(f"{B}/api/login").mock(return_value=httpx.Response(200, json={"accessToken": {"children": [{"childGuid": "G1"}]}},
                                      headers={"set-cookie": "Csrf-Token=abc; Path=/"}))
    await mashov.login(semel="123456", year=2027, username="u", password="p")
    wd = (U.now().weekday() + 1) % 7 + 1
    respx.get(f"{B}/api/students/G1/timetable").mock(return_value=httpx.Response(200, json=[
        {"timeTable": {"day": wd, "lesson": 2, "roomNum": "12"}, "groupDetails": {"subjectName": "מתמטיקה", "groupTeachers": [{"teacherName": "דנה"}]}},
        {"timeTable": {"day": 9, "lesson": 1}, "groupDetails": {}}]))
    respx.get(f"{B}/api/students/G1/grades").mock(return_value=httpx.Response(200, json=[{"subjectName": "פיזיקה", "grade": 95, "eventDate": "2026-11-01T00:00:00"}]))
    respx.get(f"{B}/api/students/G1/homework").mock(return_value=httpx.Response(200, json=[{"lessonDate": "2099-01-01", "subjectName": "מתמטיקה", "homework": "עמוד 5"}]))
    respx.get(f"{B}/api/students/G1/behave").mock(return_value=httpx.Response(200, json=[{"lessonDate": "2026-11-02", "achvaName": "איחור"}]))
    snap = await mashov.snapshot()
    assert snap["timetable_today"][0]["subject"] == "מתמטיקה" and len(snap["timetable_today"]) == 1
    assert snap["grades"][0]["grade"] == 95.0 and snap["behaviour"][0]["event"] == "איחור"
    assert (await mashov_today())["ok"] and (await mashov_grades())["ok"]

@respx.mock
async def test_mashov_bad_login_and_unset():
    assert (await mashov.health())[0] is False
    respx.post(f"{B}/api/login").mock(return_value=httpx.Response(401))
    with pytest.raises(U.ConnectorError, match="rejected"):
        await mashov.login(semel="1", year=2027, username="u", password="bad")
