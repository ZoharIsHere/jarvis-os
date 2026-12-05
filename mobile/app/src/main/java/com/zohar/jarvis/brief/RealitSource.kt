package com.zohar.jarvis.brief

import org.json.JSONObject
import java.time.LocalDate
import java.time.ZonedDateTime

/*
 * Gymnasia Realit timetable (public Shahaf site). Port of core/connectors/realit.py parse_list, _mentions, keep_exam
 * and the snapshot event rules, plus the realit part of compiler.build_school. Ids use the same stable id rule as
 * the PC (U.stable_id("realit", kind, date_iso, subject, lesson)), so ticks and seen-state survive a phone refresh.
 */

data class RealitConfig(val base: String, val cls: String, val skip: List<String>, val teachers: Map<String, String>) {
    companion object {
        /** refresh.realit from the brief, or null when the PC could not resolve the class (source "not configured"). */
        fun parse(o: JSONObject?): RealitConfig? {
            o ?: return null
            val base = o.optString("base", "").trim()
            val cls = (o.opt("cls") ?: return null).toString().trim()
            if (!base.startsWith("https://") || cls.isEmpty() || cls == "null") return null
            val skip = o.optJSONArray("skip")?.let { a -> (0 until a.length()).map { a.optString(it, "").trim() }.filter { it.isNotEmpty() } }.orEmpty()
            val teachers = LinkedHashMap<String, String>()
            o.optJSONObject("teachers")?.let { t ->
                for (k in t.keys()) {
                    val v = t.optString(k, "").trim()
                    if (k.trim().isNotEmpty() && v.isNotEmpty()) teachers[k.trim()] = v
                }
            }
            return RealitConfig(base, cls, skip, teachers)
        }
    }
}

data class RealitRow(val dateIso: String?, val subject: String?, val lesson: Int?, val teacher: String?, val text: String)

data class RealitEvent(
    val id: String, val kind: String, val title: String, val subject: String,
    val dateIso: String?, val lesson: Int?, val url: String,
)

object RealitSource {
    /** CONFIG["tabs"] order matters: exams before changes (events are sorted stably by date afterwards). */
    val TABS = listOf("exams" to "test", "changes" to "change")
    private const val MAX_EVENTS = 30

    private val DATE = Regex("""^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})""")
    private val LESSON = Regex("""(?U)שיעור\s+(\d{1,2})""")
    private val TEACHER = Regex("""(?U)בקבוצה של\s+([^,]+)""")
    private val HEB_PREFIX = Regex("^(?:ב|ו|ה|ל)")
    private val WS = Regex("(?U)\\s+")

    // ------------------------------------------------------------------ HTML (BeautifulSoup get_text(" ", strip=True))
    private val LI_OPEN = Regex("""<li\b([^>]*)>""", RegexOption.IGNORE_CASE)
    private val LI_CLOSE = Regex("""</li\s*>|<li\b""", RegexOption.IGNORE_CASE)
    private val CLASS_ATTR = Regex("""\bclass\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", RegexOption.IGNORE_CASE)
    private val B_TAG = Regex("""<b\b[^>]*>(.*?)</b\s*>""", setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL))
    private val COMMENT = Regex("""<!--.*?-->""", RegexOption.DOT_MATCHES_ALL)
    private val SCRIPT = Regex("""<(script|style)\b.*?</\1\s*>""", setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL))
    private val NODE_BREAK = Regex("""<!--.*?-->|<[^>]*>""", RegexOption.DOT_MATCHES_ALL)
    private val ENTITY = Regex("""&(#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z]+);""")
    private val NAMED = mapOf("amp" to "&", "lt" to "<", "gt" to ">", "quot" to "\"", "apos" to "'", "nbsp" to " ",
        "ndash" to "–", "mdash" to "—", "rlm" to "‏", "lrm" to "‎")

    fun unescape(s: String): String = ENTITY.replace(s) { m ->
        val e = m.groupValues[1]
        when {
            e.startsWith("#x") || e.startsWith("#X") -> e.substring(2).toIntOrNull(16)?.let { String(Character.toChars(it)) } ?: m.value
            e.startsWith("#") -> e.substring(1).toIntOrNull()?.let { String(Character.toChars(it)) } ?: m.value
            else -> NAMED[e] ?: m.value
        }
    }

    /** Text nodes, each stripped, empties dropped, joined with one space. Comments are not text (bs4 default). */
    fun textOf(html: String): String {
        return html.split(NODE_BREAK).map { unescape(it).trim { c -> c.isWhitespace() || c == ' ' } }
            .filter { it.isNotEmpty() }.joinToString(" ")
    }

    /** All <li> elements whose class list contains ChangesInfo, as inner HTML. */
    fun changesInfoItems(html: String): List<String> {
        val src = SCRIPT.replace(COMMENT.replace(html, "<!---->"), "")  // an empty comment still splits text nodes
        val out = ArrayList<String>()
        var from = 0
        while (true) {
            val m = LI_OPEN.find(src, from) ?: break
            val attrs = m.groupValues[1]
            val cls = CLASS_ATTR.find(attrs)?.let { c -> c.groupValues.drop(1).firstOrNull { it.isNotEmpty() } }.orEmpty()
            val start = m.range.last + 1
            val end = LI_CLOSE.find(src, start)?.range?.first ?: src.length
            if (cls.split(WS).any { it == "ChangesInfo" }) out += src.substring(start, end)
            from = start
        }
        return out
    }

    /** realit.parse_list rows. */
    fun parseList(html: String): List<RealitRow> = changesInfoItems(html).map { inner ->
        val text = textOf(inner)
        val b = B_TAG.find(inner)
        val iso = DATE.find(text)?.let { m ->
            try { LocalDate.of(m.groupValues[3].toInt(), m.groupValues[2].toInt(), m.groupValues[1].toInt()).toString() } catch (e: Exception) { null }
        }
        RealitRow(
            dateIso = iso,
            subject = b?.let { textOf(it.groupValues[1]) },
            lesson = LESSON.find(text)?.groupValues?.get(1)?.toIntOrNull(),
            teacher = TEACHER.find(text)?.groupValues?.get(1)?.trim(),
            text = text,
        )
    }

    // ------------------------------------------------------------------ filters
    private fun norm(x: String) = x.replace("פיסיקה", "פיזיקה")

    /** realit._mentions: 'בגרות בפיזיקה' mentions 'פיזיקה'; פיסיקה and פיזיקה count as one. */
    fun mentions(subject: String, word: String): Boolean {
        val nw = norm(word)
        return norm(subject).split(WS).filter { it.isNotEmpty() }.any { w ->
            HEB_PREFIX.replaceFirst(w, "") == nw || w == nw || w.contains(nw)
        }
    }

    /** realit.keep_exam */
    fun keepExam(subject: String, teacher: String?, skip: List<String>, teachers: Map<String, String>): Boolean {
        if (skip.any { mentions(subject, it) }) return false
        for ((subj, mine) in teachers) {
            if (mentions(subject, subj) && !teacher.isNullOrEmpty() && !teacher.contains(mine)) return false
        }
        return true
    }

    /** RealitConnector.snapshot()["events"] from the parsed exams and changes tabs. */
    fun events(tabs: Map<String, List<RealitRow>>, cfg: RealitConfig, today: LocalDate): List<RealitEvent> {
        val todayIso = today.toString()
        val out = ArrayList<RealitEvent>()
        val seen = HashSet<List<Any?>>()
        for ((tab, kind) in TABS) {
            for (row in tabs[tab].orEmpty()) {
                if (row.dateIso != null && row.dateIso < todayIso) continue
                val subject = row.subject?.takeIf { it.isNotEmpty() } ?: RefreshUtil.clip(row.text, 40)
                if (!keepExam(subject, row.teacher, cfg.skip, cfg.teachers)) continue
                val key = listOf(kind, row.dateIso, subject, row.lesson)
                if (!seen.add(key)) continue
                val title = if (kind == "test") subject else RefreshUtil.clip(row.text, 70)
                out += RealitEvent(
                    id = RefreshUtil.stableId("realit", kind, row.dateIso, subject, row.lesson),
                    kind = kind, title = RefreshUtil.clip(title, 70), subject = subject,
                    dateIso = row.dateIso, lesson = row.lesson, url = "${cfg.base}?cls=${cfg.cls}&tab=$tab",
                )
            }
        }
        return out.sortedBy { it.dateIso ?: "9999" }.take(MAX_EVENTS)
    }

    /** The realit test/change part of compiler.build_school, against the reference time (for_date 07:00). */
    fun schoolItems(events: List<RealitEvent>, now: ZonedDateTime): List<JSONObject> {
        val horizon = now.plusDays(21)
        val out = ArrayList<JSONObject>()
        for (e in events) {
            val title = RefreshUtil.clean(e.title, 100)
            if (e.kind !in setOf("test", "change") || title.isEmpty()) continue
            val due = e.dateIso?.let { RefreshUtil.parseIso(it, now.zone) }
            if (due != null && (due.isBefore(now.minusDays(1)) || due.isAfter(horizon))) continue
            out += JSONObject()
                .put("id", e.id).put("kind", e.kind).put("title", title)
                .put("detail", RefreshUtil.clean(e.subject, 60).ifEmpty { null } ?: JSONObject.NULL)
                .put("source", "realit").put("grade", JSONObject.NULL)
                .put("due_iso", if (due != null && e.kind == "test") RefreshUtil.isoSeconds(due) else JSONObject.NULL)
        }
        return BriefMerge.sortSchool(out)
    }

    fun tabUrl(cfg: RealitConfig, tab: String): String =
        cfg.base + "?cls=" + RefreshUtil.q(cfg.cls) + "&tab=" + tab

    /** Network part: GET {base}?cls={cls}&tab=exams and &tab=changes. */
    fun fetch(http: Http, cfg: RealitConfig, now: ZonedDateTime): List<JSONObject> {
        val tabs = LinkedHashMap<String, List<RealitRow>>()
        for ((tab, _) in TABS) {
            val r = http.get(tabUrl(cfg, tab), mapOf("User-Agent" to RefreshUtil.USER_AGENT))
            tabs[tab] = parseList(RefreshUtil.requireOk(r))
        }
        return schoolItems(events(tabs, cfg, now.toLocalDate()), now)
    }
}
