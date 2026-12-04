package com.zohar.jarvis.brief

import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.roundToInt

/** Pure formatting rules for the brief screen (JVM-testable, no Android imports). */
object BriefFormat {
    private const val MINUS = "−" // the design uses a true minus sign: T−2D

    /** "T−2D", "T−5H", "T−40M"; "OVERDUE" once the deadline has passed. Null when the ISO is missing or bad. */
    fun countdown(dueIso: String?, now: Instant): String? {
        val due = dueIso?.let { BriefCodec.parseInstant(it) } ?: return null
        val d = Duration.between(now, due)
        if (d.isNegative) return "OVERDUE"
        val days = d.toDays()
        val hours = d.toHours()
        return when {
            days >= 1 -> "T${MINUS}${days}D"
            hours >= 1 -> "T${MINUS}${hours}H"
            else -> "T${MINUS}${d.toMinutes()}M"
        }
    }

    /** Lead deadline line: "DUE SUN 23:59 · T−2D". */
    fun dueLine(label: String?, dueIso: String?, now: Instant): String? {
        val cd = countdown(dueIso, now)
        return listOfNotNull(label, cd).joinToString(" · ").ifBlank { null }
    }

    /** 412 -> "6:52" */
    fun hm(minutes: Int): String = "${minutes / 60}:${"%02d".format(minutes % 60)}"

    /** Hebrew duration phrase for gauge labels: "8 שעות", "שעתיים", "4:30 שעות". */
    fun hoursPhrase(minutes: Int): String = when {
        minutes == 60 -> "שעה"
        minutes == 120 -> "שעתיים"
        minutes % 60 == 0 -> "${minutes / 60} שעות"
        else -> "${hm(minutes)} שעות"
    }

    /** Fraction 0..1 for a gauge, or null when the denominator is unusable. */
    fun fraction(value: Int?, of: Int?): Float? {
        if (value == null || of == null || of <= 0) return null
        return (value.toFloat() / of).coerceIn(0f, 1f)
    }

    fun ddMM(iso: String?, zone: ZoneId): String? =
        iso?.let { BriefCodec.parseInstant(it) }?.atZone(zone)?.format(DateTimeFormatter.ofPattern("dd.MM"))

    fun hhmm(iso: String?, zone: ZoneId): String? =
        iso?.let { BriefCodec.parseInstant(it) }?.atZone(zone)?.format(DateTimeFormatter.ofPattern("HH:mm"))

    fun stamp(iso: String?, zone: ZoneId): String? =
        iso?.let { BriefCodec.parseInstant(it) }?.atZone(zone)?.format(DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm"))

    /** Bar widths as fractions, as in the design: max(2%, round(v / max * 100)%), log10 when [log]. */
    fun barWidths(values: List<Double>, log: Boolean): List<Float> {
        val vs = values.map { v -> if (log) (if (v > 0) log10(v) else 0.0) else v }
        val m = vs.maxOrNull()?.takeIf { it > 0 } ?: return values.map { 0.02f }
        return vs.map { v -> max(2, (v / m * 100).roundToInt().coerceAtMost(100)) / 100f }
    }

    /** "02" style step numbers. */
    fun stepNo(i: Int): String = "%02d".format(i + 1)

    /** Rough spoken length of Hebrew text at ~150 words a minute, as "1:10". */
    fun speakLength(text: String): String {
        val words = text.trim().split(Regex("\\s+")).count { it.isNotBlank() }
        val s = max(5, (words / 150.0 * 60).roundToInt())
        return "${s / 60}:${"%02d".format(s % 60)}"
    }

    private val SOURCE_NAMES = mapOf(
        "mitgaysim" to "מתגייסים", "lemida" to "למדה", "inbar" to "ענבר", "mashov" to "משוב",
        "realit" to "אתר הגימנסיה", "gmail" to "המייל", "garmin" to "Garmin", "notion" to "Notion",
        "calendar" to "היומן", "news" to "החדשות", "weather" to "מזג האוויר",
    )

    fun sourceName(id: String): String = SOURCE_NAMES[id.lowercase()] ?: id

    /** Footer line for skipped sources, or null when nothing was hidden. */
    fun hiddenLine(hidden: List<String>): String? {
        val names = hidden.map(::sourceName).distinct()
        return when (names.size) {
            0 -> null
            1 -> "${names[0]} לא מופיע הבוקר, כי אין בו חדש או שלא הצלחתי לגשת אליו."
            else -> "${names.dropLast(1).joinToString(", ")} ו${hebrewAnd(names.last())} לא מופיעים הבוקר, כי אין בהם חדש או שלא הצלחתי לגשת אליהם."
        }
    }

    /** Hebrew "and" prefix: a hyphen before Latin text or digits ("ו-Garmin"), attached otherwise ("ולמדה"). */
    private fun hebrewAnd(word: String): String = if (word.firstOrNull()?.let { it in '֐'..'׿' } == true) word else "-$word"

    /** Joins a sentence and a time label without doubling punctuation: "שאלה על הרישום. אתמול ב-16:40." */
    fun replyLine(summary: String?, whenLabel: String?): String? {
        val parts = listOfNotNull(summary?.trim()?.takeIf { it.isNotEmpty() }, whenLabel?.trim()?.takeIf { it.isNotEmpty() })
        if (parts.isEmpty()) return null
        return parts.joinToString(" ") { p -> if (p.last() in ".!?:") p else "$p." }
    }

    /** Section numbers are assigned in order to the sections that are actually shown: "01", "02", ... */
    fun sectionNumbers(present: List<Boolean>): List<String?> {
        var n = 0
        return present.map { if (it) "%02d".format(++n) else null }
    }
}

/**
 * Total foreground time from a UsageEvents stream. Only one app counts at a time (a new resume ends the previous
 * one), screen-off and shutdown end the current app, and every interval is clipped to [start, end).
 */
object ScreenTime {
    enum class Kind { RESUMED, PAUSED, SCREEN_OFF }

    data class Ev(val ts: Long, val pkg: String, val kind: Kind)

    fun foregroundMs(events: List<Ev>, start: Long, end: Long, ignore: Set<String> = emptySet()): Long {
        var total = 0L
        var cur: String? = null
        var since = 0L
        fun close(at: Long) {
            val c = cur ?: return
            if (c !in ignore) {
                val a = max(since, start); val b = minOf(at, end)
                if (b > a) total += b - a
            }
            cur = null
        }
        for (e in events.sortedBy { it.ts }) {
            if (e.ts >= end) break
            when (e.kind) {
                Kind.RESUMED -> { if (cur != e.pkg) { close(e.ts); cur = e.pkg; since = e.ts } }
                Kind.PAUSED -> if (e.pkg == cur) close(e.ts)
                Kind.SCREEN_OFF -> close(e.ts)
            }
        }
        close(end)
        return total
    }
}
