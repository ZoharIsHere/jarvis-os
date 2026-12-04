package com.zohar.jarvis.brief

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class BriefFormatTest {
    private val now = Instant.parse("2026-12-04T05:15:00Z") // 07:15 Israel

    @Test fun countdowns() {
        assertEquals("T−2D", BriefFormat.countdown("2026-12-06T23:59:00+02:00", now))
        assertEquals("T−6D", BriefFormat.countdown("2026-12-10T08:00:00+02:00", now))
        assertEquals("T−5H", BriefFormat.countdown("2026-12-04T12:30:00+02:00", now))
        assertEquals("T−40M", BriefFormat.countdown("2026-12-04T07:55:00+02:00", now))
        assertEquals("OVERDUE", BriefFormat.countdown("2026-12-03T23:59:00+02:00", now))
        assertNull(BriefFormat.countdown(null, now)); assertNull(BriefFormat.countdown("nope", now))
        assertEquals("DUE SUN 23:59 · T−2D", BriefFormat.dueLine("DUE SUN 23:59", "2026-12-06T23:59:00+02:00", now))
        assertEquals("DUE SUN 23:59", BriefFormat.dueLine("DUE SUN 23:59", null, now))
        assertNull(BriefFormat.dueLine(null, null, now))
    }

    @Test fun durations() {
        assertEquals("6:52", BriefFormat.hm(412)); assertEquals("3:14", BriefFormat.hm(194)); assertEquals("0:05", BriefFormat.hm(5))
        assertEquals("8 שעות", BriefFormat.hoursPhrase(480)); assertEquals("4 שעות", BriefFormat.hoursPhrase(240))
        assertEquals("שעתיים", BriefFormat.hoursPhrase(120)); assertEquals("7:30 שעות", BriefFormat.hoursPhrase(450))
        assertEquals(0.858f, BriefFormat.fraction(412, 480)!!, 0.001f)
        assertEquals(1f, BriefFormat.fraction(300, 240)!!, 0f)
        assertNull(BriefFormat.fraction(10, null)); assertNull(BriefFormat.fraction(10, 0))
    }

    @Test fun dates() {
        val tz = ZoneId.of("Asia/Jerusalem")
        assertEquals("04.12", BriefFormat.ddMM("2026-12-04T01:30:12+02:00", tz))
        assertEquals("01:29", BriefFormat.hhmm("2026-12-04T01:29:50+02:00", tz))
        assertEquals("04.12.2026 01:30", BriefFormat.stamp("2026-12-04T01:30:12+02:00", tz))
    }

    @Test fun barsMatchTheDesign() {
        // design mock: [8, 4.3, 2.5, 3] linear -> 100, 54, 31, 38 %
        assertEquals(listOf(1f, .54f, .31f, .38f), BriefFormat.barWidths(listOf(8.0, 4.3, 2.5, 3.0), false))
        // log scale [7e7, 600, 246, 2] -> 100, 35, 30, 4 % (same rounding as the mock JS)
        assertEquals(listOf(1f, .35f, .30f, .04f), BriefFormat.barWidths(listOf(7e7, 600.0, 246.0, 2.0), true))
        assertEquals(listOf(1f, .02f), BriefFormat.barWidths(listOf(10.0, 0.0), false)) // 2% floor
    }

    @Test fun hiddenAndReplies() {
        assertEquals("מתגייסים לא מופיע הבוקר, כי אין בו חדש או שלא הצלחתי לגשת אליו.", BriefFormat.hiddenLine(listOf("mitgaysim")))
        assertEquals(
            "מתגייסים, ענבר ולמדה לא מופיעים הבוקר, כי אין בהם חדש או שלא הצלחתי לגשת אליהם.",
            BriefFormat.hiddenLine(listOf("mitgaysim", "inbar", "lemida")),
        )
        assertEquals("ענבר ו-Garmin לא מופיעים הבוקר, כי אין בהם חדש או שלא הצלחתי לגשת אליהם.", BriefFormat.hiddenLine(listOf("inbar", "garmin")))
        assertNull(BriefFormat.hiddenLine(emptyList()))
        assertEquals("שאלה על הרישום. אתמול ב-16:40.", BriefFormat.replyLine("שאלה על הרישום", "אתמול ב-16:40"))
        assertEquals("שאל משהו?", BriefFormat.replyLine("שאל משהו?", null))
        assertNull(BriefFormat.replyLine(null, " "))
    }

    @Test fun numbering() {
        assertEquals(listOf("01", null, "02", "03", null, "04"), BriefFormat.sectionNumbers(listOf(true, false, true, true, false, true)))
        assertEquals("1:10", BriefFormat.speakLength((1..175).joinToString(" ") { "מילה" }))
    }

    @Test fun screenTime() {
        val day = 0L; val end = 86_400_000L; val h = 3_600_000L
        val ev = listOf(
            ScreenTime.Ev(-h, "chat", ScreenTime.Kind.RESUMED),           // in front since 23:00 the day before: counts from 00:00
            ScreenTime.Ev(h, "chat", ScreenTime.Kind.PAUSED),             // 1 h
            ScreenTime.Ev(2 * h, "launcher", ScreenTime.Kind.RESUMED),    // ignored
            ScreenTime.Ev(2 * h + 60_000, "video", ScreenTime.Kind.RESUMED),
            ScreenTime.Ev(3 * h, "video", ScreenTime.Kind.RESUMED),       // same app re-resumed: no double count
            ScreenTime.Ev(4 * h, "x", ScreenTime.Kind.SCREEN_OFF),        // ends video: 1 h 59 m
            ScreenTime.Ev(23 * h, "news", ScreenTime.Kind.RESUMED),       // still open at midnight: clipped to 1 h
        )
        val ms = ScreenTime.foregroundMs(ev, day, end, setOf("launcher"))
        assertEquals(h + (2 * h - 60_000) + h, ms)
    }
}
