package com.zohar.jarvis.brief

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class BriefParserTest {

    /** The docs/BRIEF.md section 2 example, filled out with one full world article. */
    private val full = """
    {
      "v": 1, "issue": 112,
      "generated_at": "2026-12-04T01:30:12+02:00",
      "school_synced_at": "2026-12-04T01:29:50+02:00",
      "name": "זהר", "read_minutes": 4,
      "opening": "לילה סביר: 6 שעות ו-52 דקות, והגוף התאושש ל-74.",
      "lead": {
        "title": "תרגיל 4 במבוא למדמ\"ח", "due_iso": "2026-12-06T23:59:00+02:00", "due_label": "DUE SUN 23:59",
        "progress": {"done": 4, "total": 6}, "context": "אם תשב עליו מיד אחרי התרגול.", "why": "שבוע הבא עמוס.",
        "action": {"label": "לפתוח בלמדה", "url": "https://lemida.biu.ac.il/x"}, "source": "lemida"
      },
      "replies": [ {"id": "gmail:abc", "from": "דפנה גד", "summary": "שאלה על הרישום לסמסטר ב", "when_label": "אתמול ב-16:40",
                    "source": "gmail", "action": {"label": "לענות במייל", "url": "https://mail.google.com/x"}} ],
      "today": [ {"start": "09:30", "end": "10:15", "title": "ריצה, 5 ק\"מ", "detail": "13°, בהיר"},
                 {"start": "12:00", "end": "14:00", "title": "תרגול"} ],
      "dial": { "sleep": {"start": "00:20", "end": "07:12"}, "daylight": {"sunrise": "06:24", "sunset": "16:37"} },
      "school": [ {"id": "inbar:linalg-1", "kind": "grade", "title": "ציון חדש באלגברה לינארית", "detail": "ענבר, פורסם הלילה",
                   "source": "inbar", "grade": 92, "due_iso": null},
                  {"id": "realit:t1", "kind": "test", "title": "מבחן במתמטיקה, 10.12", "detail": null, "source": "realit",
                   "due_iso": "2026-12-10T08:00:00+02:00"} ],
      "checklist": [ {"id": "notion:p1", "kind": "habit", "label": "ריצה", "done": false},
                     {"id": "notion:p2", "kind": "task", "label": "לשלוח לדפנה", "done": true} ],
      "body": { "sleep_minutes": 412, "sleep_score": 78, "sleep_target_minutes": 480, "body_battery": 74,
                "weather": {"now_c": 13, "max_c": 21, "summary": "בהיר"}, "screen_limit_minutes": 240 },
      "world": [ {
          "id": "ai-2026-12-04", "field": "ai", "tag": "AI", "title": "מודל קוד פתוח חדש רץ על 4GB VRAM", "why": "הוא נכנס לכרטיס.",
          "briefing": { "title": "השבוע בבינה מלאכותית", "summary": "מודלים קטנים ממשיכים לסגור פערים.",
                        "points": ["בשבילך: אפשר לנסות.", "כדאי לחכות."], "basis": "סיכום של 9 כתבות" },
          "article": {
              "title": "המודלים הקטנים סוגרים את הפער", "dek": "שני מודלים פתוחים חדשים.", "minutes": 4,
              "by": "נכתב על ידי JARVIS מתוך 9 מקורות", "tldr": ["א", "ב", "ג"],
              "blocks": [ ["p", "פסקה."], ["h", "כותרת"], ["q", "ציטוט"],
                          ["steps", "שלבים", ["סריקה", "זיהוי"]],
                          ["bars", "זיכרון", [["16 ביט", 8, "~8GB", false], ["פנוי", 3, "~3GB", true]], false],
                          ["bars", "לוג", [["2013", 70000000, "70,000,000"], ["יעד", 2, "2", 1]], 1],
                          ["video", "unknown kinds are skipped"] ],
              "you": "אחרי דחיסה זה נכנס.",
              "sources": [ {"title": "Example", "url": "https://example.com/a"}, {"title": "bad", "url": "javascript:alert(1)"} ]
          }
      } ],
      "hidden": ["mitgaysim"],
      "next_issue_label": "05.12 · 06:30"
    }
    """.trimIndent()

    @Test fun fullSample() {
        val b = BriefParser.parse(full)
        assertEquals(1, b.v); assertEquals(112, b.issue); assertEquals("זהר", b.name); assertEquals(4, b.readMinutes)
        val lead = b.lead!!
        assertEquals("תרגיל 4 במבוא למדמ\"ח", lead.title)
        assertEquals(Progress(4, 6), lead.progress)
        assertEquals("https://lemida.biu.ac.il/x", lead.action!!.url)
        assertEquals("דפנה גד", b.replies.single().from)
        assertEquals(2, b.today.size); assertNull(b.today[1].detail)
        assertEquals(Span("00:20", "07:12"), b.dial!!.sleep); assertEquals(Daylight("06:24", "16:37"), b.dial!!.daylight)
        assertEquals(92, b.school[0].grade); assertNull(b.school[1].grade); assertNull(b.school[1].detail)
        assertEquals(listOf(false, true), b.checklist.map { it.done })
        assertEquals(412, b.body!!.sleepMinutes); assertEquals(240, b.body!!.screenLimitMinutes); assertEquals(13, b.body!!.weather!!.nowC)
        val w = b.world.single()
        assertEquals("AI", w.tag); assertEquals(2, w.briefing!!.points.size)
        val a = w.article!!
        assertEquals(3, a.tldr.size)
        assertEquals(6, a.blocks.size) // "video" dropped
        assertTrue(a.blocks[0] is Block.P); assertTrue(a.blocks[1] is Block.H); assertTrue(a.blocks[2] is Block.Q)
        assertEquals(listOf("סריקה", "זיהוי"), (a.blocks[3] as Block.Steps).steps)
        val bars = a.blocks[4] as Block.Bars
        assertFalse(bars.log); assertTrue(bars.bars[1].accent); assertEquals(8.0, bars.bars[0].value, 0.0)
        val log = a.blocks[5] as Block.Bars
        assertTrue(log.log); assertTrue(log.bars[1].accent); assertFalse(log.bars[0].accent) // 1/0 flags as in the mock
        assertEquals(listOf("https://example.com/a"), a.sources.map { it.url }) // javascript: link rejected
        assertEquals(listOf("mitgaysim"), b.hidden)
        assertEquals("05.12 · 06:30", b.nextIssueLabel)
    }

    @Test fun missingSections() {
        val b = BriefParser.parse("""{"v":1,"issue":3,"generated_at":"2026-12-04T01:30:12+02:00","opening":"שלום."}""")
        assertNull(b.lead); assertNull(b.dial); assertNull(b.body); assertNull(b.name); assertNull(b.nextIssueLabel)
        assertTrue(b.replies.isEmpty() && b.today.isEmpty() && b.school.isEmpty() && b.checklist.isEmpty() && b.world.isEmpty() && b.hidden.isEmpty())
        assertEquals("שלום.", b.opening)
    }

    @Test fun nullsAndJunkAreTolerated() {
        val b = BriefParser.parse(
            """
            {"v":null,"issue":"7","name":null,"read_minutes":3.6,"opening":"",
             "lead":{"title":null},
             "replies":null,
             "today":[{"start":"9:30","title":"ok"},{"start":"25:00","title":"bad"},{"title":"no start"},null,5],
             "dial":{"sleep":{"start":"00:20","end":null},"daylight":null},
             "school":[{"kind":"grade","title":"ציון","grade":140},{"kind":"change","title":"חדר"}],
             "checklist":[{"id":"a","label":"x"},{"label":"no id"}],
             "body":{"sleep_minutes":null,"body_battery":null,"weather":null},
             "world":[{"title":"t","tag":null,"field":"math","briefing":{"summary":null,"points":[]},"article":{"title":"a","blocks":null,"sources":null,"tldr":null}},
                      {"tag":"X"}],
             "hidden":[null,"inbar",""]}
            """.trimIndent(),
        )
        assertEquals(1, b.v); assertEquals(7, b.issue); assertEquals(4, b.readMinutes)
        assertNull(b.opening) // empty string counts as missing
        assertNull(b.lead) // no title, no lead
        assertTrue(b.replies.isEmpty())
        assertEquals(listOf("9:30"), b.today.map { it.start })
        assertNull(b.dial) // sleep incomplete, daylight null
        assertNull(b.school[0].grade) // out of 0..100
        assertEquals("change", b.school[1].kind)
        assertEquals(listOf("a"), b.checklist.map { it.id }); assertFalse(b.checklist[0].done)
        assertNull(b.body) // nothing left
        val w = b.world.single()
        assertEquals("MATH", w.tag); assertNull(w.briefing)
        assertTrue(w.article!!.blocks.isEmpty() && w.article!!.sources.isEmpty() && w.article!!.tldr.isEmpty())
        assertEquals(listOf("inbar"), b.hidden)
    }

    @Test fun hhmm() {
        assertEquals(20, Hhmm.minutes("00:20")); assertEquals(1439, Hhmm.minutes("23:59")); assertNull(Hhmm.minutes("24:30"))
        assertEquals(108.75f, Hhmm.angle(7 * 60 + 15), 0.001f) // the spec needle at 07:15
        assertEquals(412, Hhmm.sweep(20, 432))
        assertEquals(440, Hhmm.sweep(23 * 60 + 40, 7 * 60)) // across midnight
    }
}
