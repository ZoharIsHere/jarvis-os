"""Snapshot shapes the morning brief compiler reads (docs/BRIEF.md section 2). No network."""
import json
from datetime import datetime, timedelta, timezone

import httpx, pytest, respx
from tests.connectors.conftest import set_s
from core.connectors import _util as U
from core.connectors import garmin as G, gmail as GM
from core.connectors.calendar import calendar
from core.connectors.inbar import inbar, CONFIG as IC
from core.connectors.lemida import lemida, SESSION_KEY as LSESS
from core.connectors.mashov import mashov
from core.connectors.notion import notion, set_task_done
from core.connectors.realit import realit
from core.connectors.weather import weather

# ------------------------------------------------------------------ util
def test_util_helpers():
    t = datetime(2026, 12, 4, tzinfo=U.TZ)
    assert U.extract_date("מבחן במתמטיקה ב-10/12", t) == "2026-12-10"
    assert U.extract_date("בוחן 3.1", t) == "2027-01-03"
    assert U.extract_date("מבחן 5.5.27", t) == "2027-05-05"
    assert U.extract_date("אין תאריך 31/02", t) is None
    assert U.classify_school_text("מבחן באנגלית") == "test"
    assert U.classify_school_text("שינוי חדר לשיעור 3") == "change"
    assert U.classify_school_text("יום כיף") is None
    assert U.hhmm(datetime(2026, 12, 4, 7, 5, tzinfo=timezone.utc)) == "09:05"


# ------------------------------------------------------------------ calendar
def _ics(evs):
    f = lambda d: d.astimezone(U.TZ).strftime("%Y%m%dT%H%M%S")
    body = "".join(f"BEGIN:VEVENT\nUID:{i}\nDTSTAMP:20260101T000000Z\nDTSTART;TZID=Asia/Jerusalem:{f(s)}\n"
                   f"DTEND;TZID=Asia/Jerusalem:{f(e)}\nSUMMARY:{t}\nEND:VEVENT\n" for i, (t, s, e) in enumerate(evs))
    return ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//\n" + body + "END:VCALENDAR").replace("\n", "\r\n")


@respx.mock
async def test_calendar_today_and_tomorrow(monkeypatch):
    set_s(monkeypatch, "GOOGLE_CALENDAR_ICS_URL", "https://c.test/a.ics")
    d = U.now().replace(hour=0, minute=0, second=0, microsecond=0)
    ics = _ics([("ריצה", d + timedelta(hours=9, minutes=30), d + timedelta(hours=10, minutes=15)),
                ("הרצאה", d + timedelta(hours=8), d + timedelta(hours=9)),
                ("מחר מאוחר", d + timedelta(days=1, hours=14), d + timedelta(days=1, hours=15)),
                ("מחר מוקדם", d + timedelta(days=1, hours=8, minutes=15), d + timedelta(days=1, hours=9))])
    respx.get("https://c.test/a.ics").mock(return_value=httpx.Response(200, text=ics))
    s = await calendar.snapshot()
    assert s["today"] == [{"start": "08:00", "end": "09:00", "title": "הרצאה", "all_day": False},
                          {"start": "09:30", "end": "10:15", "title": "ריצה", "all_day": False}]
    assert s["tomorrow_first"] == {"start": "08:15", "end": "09:00", "title": "מחר מוקדם", "all_day": False}
    assert len(s["next_7_days"]) == 4


# ------------------------------------------------------------------ garmin
class FG:
    def __init__(self, *a):
        pass
    def login(self, *a):
        pass
    def get_sleep_data(self, d):
        return {"dailySleepDTO": {"sleepTimeSeconds": 24720, "sleepScores": {"overall": {"value": 78}},
                                  # 2026-12-03 22:20:00Z = 00:20 Israel; 05:12Z = 07:12
                                  "sleepStartTimestampGMT": int(datetime(2026, 12, 3, 22, 20, tzinfo=timezone.utc).timestamp() * 1000),
                                  "sleepEndTimestampGMT": int(datetime(2026, 12, 4, 5, 12, tzinfo=timezone.utc).timestamp() * 1000)}}
    def get_user_summary(self, d):
        return {"bodyBatteryMostRecentValue": 70, "bodyBatteryAtWakeTime": 74}
    def get_hrv_data(self, d):
        return {}
    def get_activities_by_date(self, a, b):
        return []


async def test_garmin_brief_keys(monkeypatch):
    monkeypatch.setattr(G, "_garmin_cls", lambda: FG)
    G.garmin._api = None
    await G.garmin.login(username="a", password="b")
    s = await G.garmin.snapshot()
    assert s["sleep"]["start"] == "00:20" and s["sleep"]["end"] == "07:12"
    assert s["sleep"]["minutes"] == 412 and s["sleep"]["score"] == 78
    assert s["body_battery"]["at_wake"] == 74 and s["body_battery"]["now"] == 70


def test_garmin_local_ts_fallback():
    ms = int(datetime(2026, 12, 4, 7, 12, tzinfo=timezone.utc).timestamp() * 1000)  # wall clock encoded as UTC
    assert G._ts_hhmm({"l": ms}, "g", "l") == "07:12"
    assert G._ts_hhmm({}, "g", "l") is None


# ------------------------------------------------------------------ weather
@respx.mock
async def test_weather_brief_keys():
    respx.get("https://api.open-meteo.com/v1/forecast").mock(return_value=httpx.Response(200, json={
        "current": {"temperature_2m": 13.4, "weather_code": 0},
        "daily": {"time": ["2026-12-04"], "temperature_2m_max": [21], "temperature_2m_min": [12],
                  "precipitation_probability_max": [0], "weather_code": [1],
                  "sunrise": ["2026-12-04T06:24"], "sunset": ["2026-12-04T16:37"]}}))
    s = await weather.snapshot()
    assert s["today"] == {"now_c": 13.4, "max_c": 21, "summary_he": "בהיר", "sunrise": "06:24", "sunset": "16:37"}
    assert s["days"][0]["sky_he"] == "בהיר ברובו"


# ------------------------------------------------------------------ notion
DS = {"id": "ds1", "object": "data_source", "title": [{"plain_text": "משימות"}], "properties": {
    "Name": {"type": "title"}, "Due": {"type": "date"}, "Type": {"type": "select"},
    "Status": {"type": "status", "status": {"options": [{"id": "a", "name": "Todo"}, {"id": "b", "name": "Done"}],
                                            "groups": [{"name": "To-do", "option_ids": ["a"]},
                                                       {"name": "Complete", "option_ids": ["b"]}]}}}}


def pg(i, title, due, status, typ=None):
    return {"id": i, "url": "u", "properties": {"Name": {"title": [{"plain_text": title}]}, "Due": {"date": {"start": due}},
            "Status": {"status": {"name": status}}, "Type": {"type": "select", "select": {"name": typ} if typ else None}}}


@respx.mock
async def test_notion_checklist_and_set_done(monkeypatch):
    set_s(monkeypatch, "NOTION_TOKEN", "t")
    notion._sources = None
    today = U.now().date().isoformat()
    respx.post("https://api.notion.com/v1/search").mock(side_effect=lambda r: httpx.Response(
        200, json={"results": [DS] if b"data_source" in r.content else [], "has_more": False}))
    respx.post("https://api.notion.com/v1/data_sources/ds1/query").mock(return_value=httpx.Response(200, json={"results": [
        pg("h1", "מים", today, "Done", "Habit"), pg("t1", "תרגיל", "2020-01-01", "Todo"),
        pg("t2", "ישן שסומן", "2020-01-02", "Done")]}))
    s = await notion.snapshot()
    cl = s["checklist"]
    assert cl[0] == {"id": "h1", "label": "מים", "kind": "habit", "done": True}
    assert {"id": "t1", "label": "תרגיל", "kind": "task", "done": False} in cl
    assert all(c["id"] != "t2" for c in cl)
    assert [t["id"] for t in s["tasks_today_or_overdue"]] == ["t1"]

    respx.get("https://api.notion.com/v1/pages/t1").mock(return_value=httpx.Response(200, json={"parent": {"data_source_id": "ds1"}}))
    patch = respx.patch("https://api.notion.com/v1/pages/t1").mock(return_value=httpx.Response(200, json={}))
    assert await set_task_done("t1", True) == {"ok": True, "done": True}
    assert json.loads(patch.calls[-1].request.content)["properties"]["Status"]["status"]["name"] == "Done"
    assert (await set_task_done("t1", False))["ok"]
    assert json.loads(patch.calls[-1].request.content)["properties"]["Status"]["status"]["name"] == "Todo"
    respx.get("https://api.notion.com/v1/pages/bad").mock(return_value=httpx.Response(404, json={"message": "x"}))
    assert not (await set_task_done("bad"))["ok"]


@respx.mock
async def test_notion_checkbox_done(monkeypatch):
    set_s(monkeypatch, "NOTION_TOKEN", "t")
    notion._sources = None
    ds = {"id": "dsc", "title": [{"plain_text": "Habits"}], "properties": {
        "Name": {"type": "title"}, "Day": {"type": "date"}, "Ok": {"type": "checkbox"}}}
    respx.post("https://api.notion.com/v1/search").mock(return_value=httpx.Response(200, json={"results": [ds], "has_more": False}))
    respx.get("https://api.notion.com/v1/pages/c1").mock(return_value=httpx.Response(200, json={"parent": {"data_source_id": "dsc"}}))
    patch = respx.patch("https://api.notion.com/v1/pages/c1").mock(return_value=httpx.Response(200, json={}))
    assert (await set_task_done("c1", False))["ok"]
    assert json.loads(patch.calls[-1].request.content)["properties"]["Ok"]["checkbox"] is False


# ------------------------------------------------------------------ lemida
B = "https://lemida.biu.ac.il"
MY = '<script>M.cfg = {"sesskey":"Kj82hs9Q","userId":7};</script>'
COOKIE = "MoodleSessionbiu=abcdef0123456789"


@respx.mock
async def test_lemida_deadlines_and_replies(monkeypatch):
    lemida._reset_state()
    set_s(monkeypatch, LSESS, COOKIE)
    respx.get(f"{B}/my/").mock(return_value=httpx.Response(200, text=MY))
    ts = int((U.now() + timedelta(days=2)).timestamp())

    def h(req):
        call = json.loads(req.content)[0]
        m, a = call["methodname"], call["args"]
        if "timesort" in m:
            d = {"events": [{"id": 5, "name": "תרגיל 4", "timesort": ts, "course": {"id": 1, "fullname": "מבוא"},
                             "action": {"name": "Add submission", "url": f"{B}/mod/assign/view.php?id=9&action=editsubmission"}}]}
        elif "enrolled" in m:
            d = {"courses": [{"id": 1, "fullname": "מבוא", "shortname": "i", "progress": 60}]}
        elif m == "core_message_get_conversations":
            assert a["userid"] == 7
            d = {"conversations": [
                {"id": 3, "name": "", "unreadcount": 1, "members": [{"id": 7, "fullname": "אני"}, {"id": 21, "fullname": "דפנה גד"}],
                 "messages": [{"text": "<p>שלום, נא לחזור אליי</p>", "timecreated": ts - 1000}]},
                {"id": 4, "unreadcount": 0, "members": [], "messages": []}]}
        elif m == "message_popup_get_popup_notifications":
            d = {"notifications": [
                {"id": 11, "component": "mod_forum", "read": False, "subject": "תגובה בפורום", "smallmessage": "ענו לך",
                 "userfromfullname": "מתרגל", "timecreated": ts - 500, "contexturl": "/mod/forum/discuss.php?d=2"},
                {"id": 12, "component": "mod_forum", "read": True, "subject": "ישן", "timecreated": ts - 900},
                {"id": 13, "component": "mod_assign", "read": False, "subject": "אחר", "timecreated": ts - 800}]}
        else:
            d = {}
        return httpx.Response(200, json=[{"error": False, "data": d}])
    respx.post(f"{B}/lib/ajax/service.php").mock(side_effect=h)
    s = await lemida.snapshot()
    d = s["deadlines"][0]
    assert d["course"] == "מבוא" and d["course_progress_pct"] == 60 and d["due_iso"][:10] == (U.now() + timedelta(days=2)).date().isoformat()
    assert d["url"].startswith(f"{B}/mod/assign/view.php") and len(d["due_iso"]) == 25
    r = s["replies"]
    assert [x["kind"] for x in r] == ["message", "forum"] or [x["kind"] for x in r] == ["forum", "message"]
    msg = next(x for x in r if x["kind"] == "message")
    assert msg["from"] == "דפנה גד" and msg["summary"] == "שלום, נא לחזור אליי" and msg["url"] == f"{B}/message/index.php?id=21"
    fo = next(x for x in r if x["kind"] == "forum")
    assert fo["url"] == f"{B}/mod/forum/discuss.php?d=2" and len(r) == 2
    lemida._reset_state()


# ------------------------------------------------------------------ inbar
@respx.mock
async def test_inbar_new_grades_and_exams(monkeypatch):
    b = IC["base"]
    fut = (U.now() + timedelta(days=9)).strftime("%d/%m/%Y")
    grades = ['<table><tr><th>קורס</th><th>ציון</th></tr><tr><td>אלגברה</td><td>90</td></tr></table>',
              '<table><tr><th>קורס</th><th>ציון</th></tr><tr><td>אלגברה</td><td>90</td></tr><tr><td>לוגיקה</td><td>88</td></tr><tr><td>פטור</td><td>פטור</td></tr></table>']
    exams = f'<table><tr><th>קורס</th><th>תאריך</th></tr><tr><td>לוגיקה</td><td>{fut}</td></tr><tr><td>ישן</td><td>01/01/2020</td></tr></table>'
    respx.get(b + IC["home_path"]).mock(return_value=httpx.Response(200, text="ok"))
    respx.get(b + IC["pages"]["timetable"]).mock(return_value=httpx.Response(500))
    respx.get(b + IC["pages"]["exams"]).mock(return_value=httpx.Response(200, text=exams))
    gr = respx.get(b + IC["pages"]["grades"])
    await inbar.login(mode="cookie", cookie="ASP.NET_SessionId=s1")
    gr.mock(return_value=httpx.Response(200, text=grades[0]))
    s1 = await inbar.snapshot()
    assert s1["grades_new"] == []                       # first read is only a baseline
    assert s1["exams_upcoming"] == [{"course": "לוגיקה", "date_iso": U.extract_date(fut), "time": None, "room": None}]
    gr.mock(return_value=httpx.Response(200, text=grades[1]))
    s2 = await inbar.snapshot()
    assert [(g["course"], g["grade"]) for g in s2["grades_new"]] == [("לוגיקה", 88.0)]
    s3 = await inbar.snapshot()                         # idempotent
    assert [g["course"] for g in s3["grades_new"]] == ["לוגיקה"]


# ------------------------------------------------------------------ realit
SH = "https://realit.shahaf.site/"
PICKER = ('<form class="tt-class-form"><select name="cls"><option value="1">י - 1</option>'
          '<option value="29">יב - 4</option></select></form>')


def shahaf_page(items: str) -> str:
    body = items or '<div class="EmptyList">אין שינויים</div>'
    return f'<main>{PICKER}<ul class="tt-changes-list">{body}</ul><div class="UpdateDate"> מעודכן ל: 03.12.2026 </div></main>'


@respx.mock
async def test_realit_events(monkeypatch):
    set_s(monkeypatch, "REALIT_CLASS", "יב-4")
    set_s(monkeypatch, "REALIT_TEACHERS", "פיזיקה:תבל רמי")
    set_s(monkeypatch, "REALIT_SKIP", "מתמטיקה, משני")
    exams = ('<li class="ChangesInfo">20.12.2099, <b>מתמטיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של ליס רונה, חדר: 502</li>'
             '<li class="ChangesInfo">20.12.2099, <b>פיזיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של תבל רמי, חדר: 502</li>'
             '<li class="ChangesInfo">20.12.2099, <b>פיסיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של כהן דנה</li>'
             '<li class="ChangesInfo">01.01.2000, <b>ישן</b> שיעור 1 לכיתות: יב-4</li>'
             '<li class="ChangesInfo">03.01.2100, <b>משני</b> שיעור 1 לכיתות: יב-4</li>'
             '<li class="ChangesInfo">04.01.2100, <b>בגרות בפיזיקה</b> שיעור 4 לכיתות: יב-4</li>'
             '<li class="ChangesInfo">05.01.2100, <b>בגרות במתמטיקה - מועד ב\'</b> שיעור 1 לכיתות: יב-4</li>'
             '<li class="ChangesInfo">06.01.2100, <b>אנגלית</b> שיעור 2 לכיתות: יב-4 בקבוצה של קונטורוביץ אילנה</li>')
    changes = '<li class="ChangesInfo">21.12.2099, <b>פיסיקה</b> שיעור 2 בוטל</li>'
    msgs = '<li class="ChangesInfo">22.12.2099, <b>הודעה</b> יום ספורט</li>'

    def page(req):
        tab, cls = req.url.params.get("tab"), req.url.params.get("cls")
        if cls is not None:
            assert cls == "29"
        return httpx.Response(200, text=shahaf_page({"exams": exams, "changes": changes, "messages": msgs}[tab]))
    respx.get(url__startswith=SH).mock(side_effect=page)
    s = await realit.snapshot()
    ev = s["events"]
    assert s["class"] == "יב-4" and "error" not in s
    assert [e["title"] for e in ev] == ["פיזיקה", ev[1]["title"], "בגרות בפיזיקה", "אנגלית"]  # maths, משני, other physics group and past dropped
    assert ev[0]["date_iso"] == "2099-12-20" and ev[0]["lesson"] == 3 and ev[0]["id"].startswith("realit:")
    assert ev[1]["kind"] == "change" and "בוטל" in ev[1]["title"] and ev[1]["url"].endswith("tab=changes")
    assert s["announcements"][0]["title"].endswith("יום ספורט")


@respx.mock
async def test_realit_needs_class_and_reports_unknown(monkeypatch):
    assert (await realit.health()) == (False, "Choose your class in setup")
    set_s(monkeypatch, "REALIT_CLASS", "יג-9")
    respx.get(url__startswith=SH).mock(return_value=httpx.Response(200, text=shahaf_page("")))
    s = await realit.snapshot()
    assert s["events"] == [] and "not found" in s["error"]


# ------------------------------------------------------------------ mashov
MB = "https://web.mashov.info"


@respx.mock
async def test_mashov_events():
    respx.post(f"{MB}/api/login").mock(return_value=httpx.Response(200, json={"accessToken": {"children": [{"childGuid": "G1"}]}},
                                       headers={"set-cookie": "Csrf-Token=abc; Path=/"}))
    await mashov.login(semel="1", year=2027, username="u", password="p")
    d1 = (U.now() + timedelta(days=3)).date().isoformat()
    d2 = (U.now() + timedelta(days=1)).date().isoformat()
    respx.get(f"{MB}/api/students/G1/exams").mock(return_value=httpx.Response(200, json=[
        {"subjectName": "פיזיקה", "examDate": d1 + "T00:00:00"}, {"subjectName": "ישן", "examDate": "2020-01-01"}]))
    respx.get(f"{MB}/api/students/G1/timetable/changes").mock(return_value=httpx.Response(200, json=[
        {"subjectName": "מתמטיקה", "lesson": 3, "roomNum": "14", "oldRoomNum": "12", "lessonDate": d2}]))
    respx.get(f"{MB}/api/students/G1/homework").mock(return_value=httpx.Response(200, json=[
        {"lessonDate": d2, "subjectName": "אנגלית", "homework": f"להיערך למבחן {(U.now()+timedelta(days=5)).strftime('%d/%m')}"}]))
    ev = await mashov.events()
    assert [(e["kind"], e["subject"]) for e in ev] == [("change", "מתמטיקה"), ("test", "פיזיקה"), ("test", "אנגלית")]
    assert ev[0]["title"] == "שינוי במתמטיקה שיעור 3 חדר 12 ל14" and ev[1]["title"] == "מבחן בפיזיקה"


@respx.mock
async def test_mashov_events_endpoints_fail_softly():
    respx.post(f"{MB}/api/login").mock(return_value=httpx.Response(200, json={"accessToken": {"children": [{"childGuid": "G1"}]}},
                                       headers={"set-cookie": "Csrf-Token=abc; Path=/"}))
    await mashov.login(semel="1", year=2027, username="u", password="p")
    for k in ("exams", "timetable/changes", "homework"):
        respx.get(f"{MB}/api/students/G1/{k}").mock(return_value=httpx.Response(404))
    assert "events" not in (s := await mashov.snapshot()) and "events_error" in s


# ------------------------------------------------------------------ gmail
RAW = {
    1: ("דפנה גד <dafna@biu.ac.il>", "=?utf-8?B?16jXmdep15XXnQ==?=", 1, 100, False, "שלום זהר,\nנא לאשר הגעה.\n\n> ציטוט ישן"),
    2: ("Bot <noreply@x.com>", "Receipt", 2, 101, False, "paid"),
    3: ("Chico <chico@x.com>", "טופל", 3, 102, False, "ok"),       # thread 102 answered later by me
    4: ("Newsletter <news@x.com>", "Weekly", 4, 103, True, "hi"),   # list-unsubscribe
    5: ("Me <me@gmail.com>", "self", 5, 104, False, "x"),
}


class FakeIMAP:
    def __init__(self):
        self.mailbox = None
        self.readonly_ok = True
        self.selected = []
        self.loggedout = False

    def login(self, a, p):
        return "OK", []

    def logout(self):
        self.loggedout = True

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, box, readonly=False):
        self.selected.append((box, readonly))
        self.mailbox = "sent" if "Sent" in box else "inbox"
        return "OK", [b"1"]

    def uid(self, cmd, *a):
        now = U.now()
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(k).encode() for k in (RAW if self.mailbox == "inbox" else {9: 0}))]
        spec = a[1]
        uids = [int(x) for x in a[0].split(",")] if isinstance(a[0], str) else [int(a[0])]
        out = []
        for u in uids:
            if self.mailbox == "sent":
                hdr = f"From: me@gmail.com\r\nSubject: Re\r\nDate: {email_date(now - timedelta(hours=1))}\r\n\r\n"
                out += [(f"{u} (UID {u} X-GM-THRID 102 FLAGS (\\Seen) BODY[HEADER.FIELDS (X)] {{9}}".encode(), hdr.encode()), b")"]
                continue
            frm, subj, _, thr, auto, body = RAW[u]
            if "HEADER" in spec:
                hdr = (f"From: {frm}\r\nSubject: {subj}\r\nDate: {email_date(now - timedelta(hours=u))}\r\n"
                       + ("List-Unsubscribe: <mailto:x>\r\n" if auto else "") + "\r\n")
                out += [(f"{u} (UID {u} X-GM-THRID {thr} BODY[HEADER.FIELDS (X)] {{9}}".encode(), hdr.encode()),
                        b" FLAGS (\\Seen))" if u == 3 else b" FLAGS ())"]
            else:
                msg = (f"From: {frm}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}").encode("utf-8")
                out += [(f"{u} (UID {u} BODY[]<0> {{9}}".encode(), msg), b")"]
        return "OK", out


def email_date(d):
    import email.utils
    return email.utils.format_datetime(d)


async def test_gmail_needs_reply(monkeypatch):
    fake = FakeIMAP()
    monkeypatch.setattr(GM, "_connect", lambda a, p: fake)
    with pytest.raises(U.ConnectorError):
        await GM.gmail.needs_reply()                    # not set up
    set_s(monkeypatch, "GMAIL_ADDRESS", "me@gmail.com")
    set_s(monkeypatch, "GMAIL_APP_PASSWORD", "abcdabcdabcdabcd")
    s = await GM.gmail.snapshot()
    assert [i["from"] for i in s["needs_reply"]] == ["דפנה גד"]
    i = s["needs_reply"][0]
    assert i["subject"] == "רישום"                        # RFC2047 subject decoded
    assert i["snippet"] == "שלום זהר, נא לאשר הגעה." and i["unread"] is True
    assert i["url"] == f"https://mail.google.com/mail/u/0/#all/{100:x}" and i["id"] == f"gmail:{100:x}"
    assert all(ro for _, ro in fake.selected) and fake.loggedout   # always read-only (EXAMINE)
    assert (await GM.gmail.health())[0]


async def test_gmail_login_stores_in_keyring_only(monkeypatch):
    seen = {}
    def conn(a, p):
        seen["p"] = p
        return FakeIMAP()
    monkeypatch.setattr(GM, "_connect", conn)
    await GM.gmail.login(username=" me@gmail.com ", password="abcd abcd abcd abcd")
    assert seen["p"] == "abcdabcdabcdabcd"
    from core.security.secrets import get_secret
    assert get_secret("GMAIL_ADDRESS") == "me@gmail.com" and get_secret("GMAIL_APP_PASSWORD") == "abcdabcdabcdabcd"
    assert GM.gmail.private and GM.gmail.secrets[0].kind == "login"


async def test_gmail_bad_password(monkeypatch):
    import imaplib
    def conn(a, p):
        raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials (Failure)")
    monkeypatch.setattr(GM, "_connect", conn)
    with pytest.raises(U.ConnectorError, match="rejected") as e:
        await GM.gmail.login(username="a@b.c", password="secretpw")
    assert "secretpw" not in str(e.value)
    set_s(monkeypatch, "GMAIL_ADDRESS", "a@b.c"); set_s(monkeypatch, "GMAIL_APP_PASSWORD", "secretpw")
    ok, err = await GM.gmail.health()
    assert not ok and "secretpw" not in err
    assert "error" in await GM.gmail.snapshot()
