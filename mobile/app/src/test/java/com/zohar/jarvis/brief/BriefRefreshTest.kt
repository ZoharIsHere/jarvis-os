package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDate
import java.time.ZonedDateTime

class BriefRefreshTest {
    private val tz = RefreshUtil.TZ
    private val clock = { Instant.parse("2026-12-05T04:30:00Z") } // 06:30 Israel
    private val keptTestId = RefreshUtil.stableId("realit", "test", "2026-12-20", "פיזיקה", 3)

    private fun pcBrief(): JSONObject = JSONObject("""{
      "v": 1, "issue": 112, "for_date": "2026-12-05", "generated_at": "2026-12-04T19:45:00+02:00",
      "refreshed_at": null, "refresh_status": {},
      "refresh": {"realit": {"base": "https://realit.shahaf.site/", "cls": "28", "skip": ["מתמטיקה"], "teachers": {"פיזיקה": "תבל רמי"}},
                  "weather": {"lat": 31.973, "lon": 34.7925, "tz": "Asia/Jerusalem"},
                  "calendar": true, "gmail": true, "garmin": true},
      "name": "זהר",
      "opening": "בוקר טוב, זהר. הדבר המרכזי להיום: תרגיל 4. ביומן 2 פריטים, הראשון בשעה 08:00.",
      "replies": [{"id": "gmail:old", "from": "ישן", "summary": "ישן", "source": "gmail"},
                  {"id": "lemida:7", "from": "למידה", "summary": "הודעה בפורום", "source": "lemida"}],
      "today": [{"start": "08:00", "end": "08:45", "title": "מתמטיקה", "detail": "504", "source": "mashov"},
                {"start": "16:30", "end": "18:00", "title": "חוג שחמט", "detail": null, "source": "calendar"}],
      "school": [{"id": "lemida:1", "kind": "assignment", "title": "תרגיל 4", "source": "lemida", "due_iso": "2026-12-06T23:59:00+02:00"},
                 {"id": "$keptTestId", "kind": "test", "title": "פיזיקה", "source": "realit", "due_iso": "2026-12-20T00:00:00+02:00"},
                 {"id": "realit:gone", "kind": "change", "title": "שינוי ישן", "source": "realit", "due_iso": null},
                 {"id": "realit:ann", "kind": "announcement", "title": "יום ספורט", "source": "realit", "due_iso": null}],
      "body": {"sleep_minutes": 380, "sleep_score": 60, "sleep_target_minutes": 480, "body_battery": 40,
               "weather": {"now_c": 18, "max_c": 21, "summary": "מעונן"}, "screen_limit_minutes": 240},
      "hidden": ["realit", "mitgaysim"]
    }""")

    private val exams = """<li class="ChangesInfo">20.12.2026, <b>פיזיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של תבל רמי</li>""" +
        """<li class="ChangesInfo">20.12.2026, <b>מתמטיקה</b> שיעור 3 לכיתות: י-1 בקבוצה של קצמן יוליה, חדר: 504</li>"""
    private val changes = """<li class="ChangesInfo">07.12.2026, <b>אנגלית</b> שיעור 2 בוטל</li>"""
    private val weather = """{"current":{"temperature_2m":12.5,"weather_code":0},
        "daily":{"time":["2026-12-05","2026-12-06"],"temperature_2m_max":[20.5,22.0],"weather_code":[1,3],"sunrise":["2026-12-05T06:24","x"],"sunset":["2026-12-05T16:37","x"]}}"""

    private fun http(calendarCode: Int = 500) = FakeHttp { url ->
        when {
            url.startsWith("https://realit.shahaf.site/") -> HttpResp(200, if (url.endsWith("tab=exams")) exams else changes)
            url.startsWith(WeatherSource.URL) -> HttpResp(200, weather)
            url.startsWith("https://calendar.google.com/") -> HttpResp(calendarCode, CalendarSourceTest.ICS)
            else -> HttpResp(404, "")
        }
    }

    private val noGarmin = object : GarminState {
        override fun displayName(): String? = null
        override fun saveDisplayName(name: String) {}
    }

    private val creds = Creds(null, GmailCreds("zohar@gmail.com", "pw"), listOf("https://calendar.google.com/calendar/ical/me/private-x/basic.ics"))
    private val newGmail = JSONObject().put("id", "gmail:1a2b").put("from", "דפנה גד").put("summary", "רישום").put("source", "gmail")

    private fun refresher(h: Http, gmail: (GmailCreds, ZonedDateTime, ZonedDateTime) -> List<JSONObject> = { _, _, _ -> listOf(newGmail) }) =
        BriefRefresh(h, noGarmin, clock, tz, gmail)

    private fun ids(a: JSONArray) = (0 until a.length()).map { a.getJSONObject(it).getString("id") }

    @Test fun eachSourceReplacesOnlyItsOwnEntries() {
        val out = refresher(http()).run(pcBrief().toString(), creds)!!
        val b = JSONObject(out.json)
        assertEquals(mapOf("weather" to "ok", "garmin" to "no credentials on the phone", "realit" to "ok", "calendar" to "HTTP 500", "gmail" to "ok"), out.status)
        assertTrue(out.anyOk)

        // school: realit tests and changes replaced (same stable id for the unchanged test), others untouched
        val school = b.getJSONArray("school")
        val changeId = RefreshUtil.stableId("realit", "change", "2026-12-07", "אנגלית", 2)
        assertEquals(listOf(keptTestId, "lemida:1", changeId, "realit:ann"), ids(school))

        // calendar failed: the PC's today[] stays exactly as it was
        assertEquals(pcBrief().getJSONArray("today").toString(), b.getJSONArray("today").toString())

        // replies: fresh gmail first, lemida kept, stale gmail gone
        assertEquals(listOf("gmail:1a2b", "lemida:7"), ids(b.getJSONArray("replies")))

        // weather overwritten (half-to-even rounding), garmin data untouched
        val body = b.getJSONObject("body")
        val w = body.getJSONObject("weather")
        assertEquals(listOf<Any>(12, 20, "בהיר"), listOf(w.get("now_c"), w.get("max_c"), w.get("summary")))
        assertEquals(380, body.getInt("sleep_minutes"))

        // only fresh values reach the opening: weather yes, last-but-one night's sleep no
        assertEquals("בוקר טוב, זהר. בחוץ 12 מעלות, בהיר. הדבר המרכזי להיום: תרגיל 4. ביומן 2 פריטים, הראשון בשעה 08:00.", b.getString("opening"))
        assertEquals(JSONArray(listOf("mitgaysim")).toString(), b.getJSONArray("hidden").toString())
        assertEquals("2026-12-05T06:30:00+02:00", b.getString("refreshed_at"))
        assertEquals("HTTP 500", b.getJSONObject("refresh_status").getString("calendar"))

        // a second run does not stack the sentence, and a working calendar now replaces only its entries
        val again = JSONObject(refresher(http(200)).run(out.json, creds)!!.json)
        assertEquals(b.getString("opening"), again.getString("opening"))
        val today = again.getJSONArray("today")
        val titles = (0 until today.length()).map { today.getJSONObject(it).getString("title") }
        assertEquals(listOf("יום הולדת לנוגה", "ריצה בוקר", "Call sync", "מתמטיקה", "מסיבה"), titles)
        assertEquals("12°, בהיר", today.getJSONObject(1).getString("detail")) // run entry uses the fresh weather
    }

    @Test fun totalFailureKeepsThePcBrief() {
        val down = FakeHttp { HttpResp(503, "") }
        val out = refresher(down) { _, _, _ -> throw java.net.SocketTimeoutException("imap.gmail.com") }.run(pcBrief().toString(), creds)!!
        assertFalse(out.anyOk)
        assertEquals("timed out", out.status["gmail"])
        val b = JSONObject(out.json)
        val pc = pcBrief()
        for (k in listOf("school", "today", "replies", "body", "hidden")) assertEquals(k, pc.get(k).toString(), b.get(k).toString())
        assertEquals(pc.getString("opening"), b.getString("opening"))
        assertTrue(b.isNull("refreshed_at"))
    }

    @Test fun expiredGarminTokenIsAStatusNotARefresh() {
        val h = http(200)
        val out = refresher(h).run(pcBrief().toString(), creds.copy(garmin = GarminCreds("t", clock().epochSecond - 1)))!!
        assertEquals("token expired", out.status["garmin"])
        assertTrue(h.gets.none { it.first.contains("garmin") } && h.posts.isEmpty())
        val b = JSONObject(out.json)
        assertEquals(380, b.getJSONObject("body").getInt("sleep_minutes"))      // the PC's values stay
        assertFalse(b.getString("opening").contains("ישנת"))
    }

    @Test fun noRefreshBlockMeansNothingToDo() {
        val b = pcBrief(); b.remove("refresh")
        assertNull(refresher(http()).run(b.toString(), creds))
        val noRealit = pcBrief(); noRealit.getJSONObject("refresh").remove("realit")
        assertEquals("not configured", refresher(http()).run(noRealit.toString(), creds)!!.status["realit"])
    }

    @Test fun garminFeedsBodyDialAndOpening() {
        val b = pcBrief()
        BriefMerge.setGarmin(b, GarminDay(412, 78, "00:20", "07:12", 74))
        BriefMerge.applyOpening(b, b.getJSONObject("body"), JSONObject().put("now_c", 13).put("summary", "בהיר"))
        assertEquals("בוקר טוב, זהר. ישנת 6 שעות ו-52 דקות, עם ציון שינה 78. בחוץ 13 מעלות, בהיר. הדבר המרכזי להיום: תרגיל 4. ביומן 2 פריטים, הראשון בשעה 08:00.", b.getString("opening"))
        assertEquals(74, b.getJSONObject("body").getInt("body_battery"))
        assertEquals("00:20", b.getJSONObject("dial").getJSONObject("sleep").getString("start"))
        // an opening without the greeting gets the sentences in front
        val c = JSONObject().put("opening", "יום עמוס.")
        BriefMerge.applyOpening(c, JSONObject().put("sleep_minutes", 420), JSONObject().put("now_c", 9).put("summary", JSONObject.NULL))
        assertEquals("ישנת 7 שעות. בחוץ 9 מעלות. יום עמוס.", c.getString("opening"))
    }

    @Test fun todayMergeDedupesAndKeepsOtherSources() {
        val b = pcBrief()
        BriefMerge.replaceToday(b, listOf(
            JSONObject().put("start", "08:00").put("end", "08:45").put("title", "מתמטיקה").put("source", "calendar"), // same slot as the school row
            JSONObject().put("start", "07:00").put("end", JSONObject.NULL).put("title", "ריצה").put("source", "calendar"),
        ))
        val t = b.getJSONArray("today")
        assertEquals(2, t.length())
        assertEquals("07:00", t.getJSONObject(0).getString("start"))
        assertEquals("mashov", t.getJSONObject(1).getString("source"))  // the PC's row wins the exact-duplicate tie
    }

    @Test fun autoRefreshRules() {
        val b = pcBrief()
        fun at(s: String) = ZonedDateTime.parse(s)
        assertTrue(BriefMerge.shouldAutoRefresh(b, at("2026-12-05T06:00:00+02:00[Asia/Jerusalem]")))
        assertFalse(BriefMerge.shouldAutoRefresh(b, at("2026-12-05T04:59:00+02:00[Asia/Jerusalem]")))   // before 05:00
        assertFalse(BriefMerge.shouldAutoRefresh(b, at("2026-12-04T20:00:00+02:00[Asia/Jerusalem]")))   // tomorrow's issue
        b.put("refreshed_at", "2026-12-05T06:30:00+02:00")
        assertFalse(BriefMerge.shouldAutoRefresh(b, at("2026-12-05T08:29:00+02:00[Asia/Jerusalem]")))
        assertTrue(BriefMerge.shouldAutoRefresh(b, at("2026-12-05T08:31:00+02:00[Asia/Jerusalem]")))
        assertTrue(BriefMerge.refreshable(b, LocalDate.of(2026, 12, 5)))
        assertFalse(BriefMerge.refreshable(b, LocalDate.of(2026, 12, 6)))
    }

    @Test fun refreshedCacheSurvivesTheSameDrop() {
        val refreshed = pcBrief().put("refreshed_at", "2026-12-05T06:30:00+02:00").toString()
        assertTrue(BriefMerge.keepCached(refreshed, pcBrief()))
        assertFalse(BriefMerge.keepCached(pcBrief().toString(), pcBrief()))                       // never refreshed
        assertFalse(BriefMerge.keepCached(refreshed, pcBrief().put("generated_at", "2026-12-04T20:45:00+02:00"))) // new build
        assertFalse(BriefMerge.keepCached(null, pcBrief()))
    }

    @Test fun pythonRounding() {
        assertEquals(listOf(12, 14, 0, 2, 8), listOf(12.5, 13.5, -0.5, 2.4999, 7.5).map { RefreshUtil.pyRound(it) })
    }
}
