package com.zohar.jarvis.brief

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** Expected values were produced by core/connectors/realit.py + compiler.build_school on the same HTML. */
class RealitSourceTest {
    private val exams = """<ul><li class="ChangesInfo">20.12.2026, <b>מתמטיקה</b> שיעור 3 לכיתות: י-1 בקבוצה של קצמן יוליה, חדר: 504</li>""" +
        """<li class="ChangesInfo extra">20.12.2026, <b>פיזיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של תבל רמי, חדר: 502</li>""" +
        """<li class="ChangesInfo">20.12.2026, <b>פיסיקה</b> שיעור 3 לכיתות: יב-4 בקבוצה של כהן דנה</li>""" +
        """<li class="ChangesInfo">01.01.2000, <b>ישן</b> שיעור 1 לכיתות: יב-4</li>""" +
        """<li class="ChangesInfo">04.12.2026, <b>בגרות בפיזיקה</b> שיעור 4 לכיתות: יב-4</li>""" +
        """<li class="ChangesInfo">06.12.2026, <b>אנגלית &amp; ספרות</b> שיעור 2 לכיתות: יב-4 בקבוצה של קונטורוביץ אילנה</li>""" +
        """<li class="ChangesInfo">06.12.2026, <b>אנגלית &amp; ספרות</b> שיעור 2 לכיתות: יב-4 בקבוצה של לוי</li>""" +
        """<li class="ChangesInfo">30.01.2027, <b>היסטוריה</b> שיעור 1</li>""" +
        """<li class="Other">07.12.2026, <b>לא</b> שיעור 1</li></ul>"""
    private val changes = """<li class="ChangesInfo">07.12.2026, <b>פיסיקה</b> שיעור 2 בוטל, הועבר לחדר 12 בגלל טיול שנתי של השכבה כולה</li>""" +
        """<li class="ChangesInfo">08.12.2026, <!-- x --> שיעור 5 מילוי מקום</li>"""
    private val cfg = RealitConfig("https://realit.shahaf.site/", "28", listOf("מתמטיקה"), mapOf("פיזיקה" to "תבל רמי"))

    @Test fun parsesTheBriefExampleRow() {
        val r = RealitSource.parseList("""<li class="ChangesInfo">20.12.2026, <b>מתמטיקה</b> שיעור 3 לכיתות: י-1 בקבוצה של קצמן יוליה, חדר: 504</li>""").single()
        assertEquals("2026-12-20", r.dateIso)
        assertEquals("מתמטיקה", r.subject)
        assertEquals(3, r.lesson)
        assertEquals("קצמן יוליה", r.teacher)
        assertEquals("20.12.2026, מתמטיקה שיעור 3 לכיתות: י-1 בקבוצה של קצמן יוליה, חדר: 504", r.text)
    }

    @Test fun parseListMatchesBeautifulSoup() {
        val rows = RealitSource.parseList(exams)
        assertEquals(8, rows.size) // li.Other is not a ChangesInfo row
        assertEquals("אנגלית & ספרות", rows[5].subject)
        assertEquals("קונטורוביץ אילנה", rows[5].teacher)
        assertEquals("30.01.2027, היסטוריה שיעור 1", rows[7].text)
        val ch = RealitSource.parseList(changes)
        assertEquals(null, ch[1].subject)
        assertEquals("08.12.2026, שיעור 5 מילוי מקום", ch[1].text) // comments are not text
        assertEquals(5, ch[1].lesson)
    }

    @Test fun mentionsAndKeepExamLikePython() {
        val m = listOf("בגרות בפיזיקה" to "פיזיקה", "פיסיקה" to "פיזיקה", "לפיזיקה מעשית" to "פיזיקה", "מתמטיקה" to "מתמ",
            "ספרות" to "פיזיקה", "והיסטוריה" to "היסטוריה").map { RealitSource.mentions(it.first, it.second) }
        assertEquals(listOf(true, true, true, true, false, true), m)
        val t = mapOf("פיזיקה" to "תבל רמי")
        assertTrue(RealitSource.keepExam("פיזיקה", "תבל רמי", emptyList(), t))
        assertFalse(RealitSource.keepExam("פיזיקה", "כהן", emptyList(), t))
        assertTrue(RealitSource.keepExam("פיזיקה", null, emptyList(), t)) // bagrut rows have no teacher
        assertFalse(RealitSource.keepExam("משני מתמטיקה", null, listOf("משני"), emptyMap()))
    }

    @Test fun stableIdsMatchThePc() {
        assertEquals("realit:314e477d71", RefreshUtil.stableId("realit", "change", null, "x", null))
        assertEquals("realit:b7061fb9bc", RefreshUtil.stableId("realit", "test", "2026-12-20", "מתמטיקה", 3))
    }

    @Test fun schoolItemsMatchBuildSchool() {
        val tabs = mapOf("exams" to RealitSource.parseList(exams), "changes" to RealitSource.parseList(changes))
        val ref = RefreshUtil.referenceTime(LocalDate.of(2026, 12, 5))
        val items = RealitSource.schoolItems(RealitSource.events(tabs, cfg, ref.toLocalDate()), ref)
        assertEquals(listOf("realit:ea42067860", "realit:8bf4d1e642", "realit:36da8c25b6", "realit:8b04f6fd6f"), items.map { it.getString("id") })
        assertEquals("אנגלית & ספרות", items[0].getString("title"))
        assertEquals("2026-12-06T00:00:00+02:00", items[0].getString("due_iso"))
        assertEquals("2026-12-20T00:00:00+02:00", items[1].getString("due_iso"))
        assertEquals("07.12.2026, פיסיקה שיעור 2 בוטל, הועבר לחדר 12 בגלל טיול שנתי של השכב…", items[2].getString("title"))
        assertTrue(items[2].isNull("due_iso"))
        assertEquals("פיסיקה", items[2].getString("detail"))
        assertEquals("08.12.2026, שיעור 5 מילוי מקום", items[3].getString("detail"))
        assertTrue(items.all { it.getString("source") == "realit" && it.isNull("grade") })
    }

    @Test fun fetchUsesBothTabsAndFailsOnHttpError() {
        val urls = ArrayList<String>()
        val http = FakeHttp { url -> urls += url; HttpResp(200, if (url.endsWith("tab=exams")) exams else changes) }
        val items = RealitSource.fetch(http, cfg, RefreshUtil.referenceTime(LocalDate.of(2026, 12, 5)))
        assertEquals(4, items.size)
        assertEquals(listOf("https://realit.shahaf.site/?cls=28&tab=exams", "https://realit.shahaf.site/?cls=28&tab=changes"), urls)
        try {
            RealitSource.fetch(FakeHttp { HttpResp(503, "") }, cfg, RefreshUtil.referenceTime(LocalDate.of(2026, 12, 5)))
            throw AssertionError("expected failure")
        } catch (e: HttpStatusError) {
            assertEquals("HTTP 503", RefreshUtil.describe(e))
        }
    }

    @Test fun configNeedsClassAndHttpsBase() {
        assertEquals(null, RealitConfig.parse(null))
        assertEquals(null, RealitConfig.parse(org.json.JSONObject().put("base", "http://x/").put("cls", "28")))
        val c = RealitConfig.parse(org.json.JSONObject("""{"base":"https://realit.shahaf.site/","cls":"28","skip":["מתמטיקה",""],"teachers":{"פיזיקה":"תבל רמי"}}"""))!!
        assertEquals(listOf("מתמטיקה"), c.skip)
        assertEquals("תבל רמי", c.teachers["פיזיקה"])
    }
}

/** Routes every request to [handler]; POST bodies are recorded. */
class FakeHttp(private val handler: (String) -> HttpResp) : Http {
    val posts = ArrayList<Triple<String, Map<String, String>, String>>()
    val gets = ArrayList<Pair<String, Map<String, String>>>()
    override fun get(url: String, headers: Map<String, String>): HttpResp { gets += url to headers; return handler(url) }
    override fun post(url: String, headers: Map<String, String>, body: ByteArray, contentType: String): HttpResp {
        posts += Triple(url, headers, String(body, Charsets.UTF_8))
        return handler(url)
    }
}
