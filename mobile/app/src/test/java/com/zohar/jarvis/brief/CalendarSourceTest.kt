package com.zohar.jarvis.brief

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/**
 * Expected rows were produced by the PC: CalendarConnector.parse (icalendar + recurring_ical_events) ->
 * brief_view -> compiler.build_today, weather {"now_c": 13, "summary": "בהיר"}, on the same ICS text.
 */
class CalendarSourceTest {
    private val weather = JSONObject().put("now_c", 13).put("max_c", 20).put("summary", "בהיר")

    private fun day(d: String): String {
        val items = CalendarSource.todayItems(CalendarSource.occurrencesOn(Ics.parse(ICS, RefreshUtil.TZ), LocalDate.parse(d)), weather)
        return items.joinToString(" | ") {
            val end = if (it.isNull("end")) "None" else it.getString("end")
            val detail = if (it.isNull("detail")) "" else it.getString("detail")
            "${it.getString("start")}-$end ${it.getString("title")} [$detail]"
        }
    }

    @Test fun singleUtcAllDayAndOvernight() {
        assertEquals("00:00-23:59 יום הולדת לנוגה [כל היום] | 06:30-07:15 ריצה בוקר [13°, בהיר] | 08:00-09:00 Call sync [] | 23:00-01:00 מסיבה []", day("2026-12-05"))
    }

    @Test fun weeklyByDayWithExdateAndUntil() {
        assertEquals("16:30-18:00 חוג שחמט []", day("2026-12-09"))
        assertEquals("", day("2026-12-10"))                   // EXDATE
        assertEquals("16:30-18:00 חוג שחמט [] | 17:00-18:00 Weekly UTC []", day("2026-12-28"))   // last Monday before UNTIL
        assertEquals("10:00-11:00 פגישה דו שבועית [] | 17:00-18:00 Weekly UTC []", day("2027-01-04")) // after UNTIL
    }

    @Test fun overridesIntervalUtcSeriesAndDateUntil() {
        // RECURRENCE-ID moves the 10:00 instance to 14:00; the UTC-anchored weekly keeps 15:00Z (17:00 in winter)
        assertEquals("14:00-15:00 פגישה דו שבועית הוזזה [] | 16:30-18:00 חוג שחמט [] | 17:00-18:00 Weekly UTC []", day("2026-12-07"))
        assertEquals("10:00-11:00 פגישה דו שבועית [] | 16:30-18:00 חוג שחמט [] | 17:00-18:00 Weekly UTC []", day("2026-12-21"))
        assertEquals("", day("2026-12-08"))
    }

    @Test fun dailyCountAndDurationWithInterval() {
        assertEquals("06:30-07:15 ריצה בוקר [13°, בהיר] | 20:00-20:45 Duration rule []", day("2026-12-01"))
        assertEquals("06:30-07:15 ריצה בוקר [13°, בהיר] | 16:30-18:00 חוג שחמט []", day("2026-12-03"))
        assertEquals("06:30-07:15 ריצה בוקר [13°, בהיר] | 20:00-20:45 Duration rule [] | 23:00-01:00 מסיבה []", day("2026-12-04"))
        assertEquals("", day("2026-12-06"))                   // COUNT=5 ends on 12-05
    }

    @Test fun itemsAreTaggedAndParsingIsRobust() {
        val items = CalendarSource.todayItems(CalendarSource.occurrencesOn(Ics.parse(ICS, RefreshUtil.TZ), LocalDate.parse("2026-12-05")), null)
        assertTrue(items.all { it.getString("source") == "calendar" })
        assertTrue(items[1].isNull("detail"))                 // no weather, no run detail
        assertEquals("מתנ\"ס, ראשון", Ics.parse(ICS, RefreshUtil.TZ).first().location) // \, unescaped, VALARM skipped
        assertEquals(emptyList<Ics.Event>(), Ics.parse("garbage", RefreshUtil.TZ))
    }

    @Test fun fetchFailsWholeSourceWithoutLeakingTheUrl() {
        val secret = "https://calendar.google.com/calendar/ical/me/private-SECRET/basic.ics"
        try {
            CalendarSource.fetch(FakeHttp { HttpResp(404, "") }, listOf(secret), LocalDate.parse("2026-12-05"), null)
            throw AssertionError("expected failure")
        } catch (e: Exception) {
            assertEquals("HTTP 404", RefreshUtil.describe(e))
        }
        val ok = CalendarSource.fetch(FakeHttp { HttpResp(200, ICS) }, listOf(secret), LocalDate.parse("2026-12-05"), weather)
        assertEquals(4, ok.size)
    }

    companion object {
        val ICS = """
BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
BEGIN:VTIMEZONE
TZID:Asia/Jerusalem
BEGIN:STANDARD
TZOFFSETFROM:+0300
TZOFFSETTO:+0200
TZNAME:IST
DTSTART:19701025T020000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261102T163000
DTEND;TZID=Asia/Jerusalem:20261102T180000
RRULE:FREQ=WEEKLY;UNTIL=20261231T215959Z;BYDAY=MO,WE,TH
EXDATE;TZID=Asia/Jerusalem:20261210T163000
UID:weekly1@google.com
SUMMARY:חוג שחמט
LOCATION:מתנ"ס\, ראשון
BEGIN:VALARM
ACTION:DISPLAY
TRIGGER:-PT10M
END:VALARM
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261201T063000
DTEND;TZID=Asia/Jerusalem:20261201T071500
RRULE:FREQ=DAILY;COUNT=5
UID:daily1@google.com
SUMMARY:ריצה בוקר
END:VEVENT
BEGIN:VEVENT
DTSTART:20261205T060000Z
DTEND:20261205T070000Z
UID:utc1@google.com
SUMMARY:Call / sync
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261205
DTEND;VALUE=DATE:20261206
UID:allday1@google.com
SUMMARY:יום הולדת לנוגה
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261109T100000
DTEND;TZID=Asia/Jerusalem:20261109T110000
RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO
UID:biweekly@google.com
SUMMARY:פגישה דו שבועית
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261207T140000
DTEND;TZID=Asia/Jerusalem:20261207T150000
RECURRENCE-ID;TZID=Asia/Jerusalem:20261207T100000
UID:biweekly@google.com
SUMMARY:פגישה דו שבועית הוזזה
END:VEVENT
BEGIN:VEVENT
DTSTART:20260803T150000Z
DTEND:20260803T160000Z
RRULE:FREQ=WEEKLY
UID:utcweekly@google.com
SUMMARY:Weekly UTC
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261204T230000
DTEND;TZID=Asia/Jerusalem:20261205T010000
UID:late@google.com
SUMMARY:מסיבה
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Jerusalem:20261201T200000
DURATION:PT45M
RRULE:FREQ=DAILY;INTERVAL=3;UNTIL=20261207
UID:dur@google.com
SUMMARY:Duration rule
END:VEVENT
END:VCALENDAR
""".trimStart('\n')
    }
}
