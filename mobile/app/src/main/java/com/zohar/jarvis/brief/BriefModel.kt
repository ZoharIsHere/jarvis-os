package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject

/*
 * Brief JSON v1 (docs/BRIEF.md section 2). Every field is optional on the wire: missing, null or wrongly typed
 * values become null / empty, and the UI hides any section that ends up null or empty. Pure Kotlin + org.json so
 * the parser runs in JVM unit tests.
 */

data class Action(val label: String, val url: String)
data class Progress(val done: Int, val total: Int)

data class Lead(
    val title: String,
    val dueIso: String?,
    val dueLabel: String?,
    val progress: Progress?,
    val context: String?,
    val why: String?,
    val action: Action?,
    val source: String?,
)

data class Reply(val id: String, val from: String, val summary: String?, val whenLabel: String?, val source: String?, val action: Action?)
data class TodayEvent(val start: String, val end: String?, val title: String, val detail: String?)
data class Span(val start: String, val end: String)
data class Daylight(val sunrise: String, val sunset: String)
data class Dial(val sleep: Span?, val daylight: Daylight?)

data class SchoolItem(
    val id: String,
    val kind: String,
    val title: String,
    val detail: String?,
    val source: String?,
    val grade: Int?,
    val dueIso: String?,
)

data class CheckItem(val id: String, val kind: String, val label: String, val done: Boolean)

data class Weather(val nowC: Int?, val maxC: Int?, val summary: String?)

data class Body(
    val sleepMinutes: Int?,
    val sleepScore: Int?,
    val sleepTargetMinutes: Int?,
    val bodyBattery: Int?,
    val weather: Weather?,
    val screenLimitMinutes: Int?,
)

data class Briefing(val title: String?, val summary: String?, val points: List<String>, val basis: String?)

sealed interface Block {
    data class P(val text: String) : Block
    data class H(val text: String) : Block
    data class Q(val text: String) : Block
    data class Steps(val caption: String, val steps: List<String>) : Block
    data class Bars(val caption: String, val bars: List<Bar>, val log: Boolean) : Block
}

data class Bar(val label: String, val value: Double, val display: String, val accent: Boolean)
data class Source(val title: String, val url: String)

data class Article(
    val title: String,
    val dek: String?,
    val minutes: Int?,
    val by: String?,
    val tldr: List<String>,
    val blocks: List<Block>,
    val you: String?,
    val sources: List<Source>,
)

data class WorldItem(
    val id: String,
    val field: String?,
    val tag: String,
    val title: String,
    val why: String?,
    val briefing: Briefing?,
    val article: Article?,
)

data class Brief(
    val v: Int,
    val issue: Int?,
    val generatedAt: String?,
    val schoolSyncedAt: String?,
    val name: String?,
    val readMinutes: Int?,
    val opening: String?,
    val lead: Lead?,
    val replies: List<Reply>,
    val today: List<TodayEvent>,
    val dial: Dial?,
    val school: List<SchoolItem>,
    val checklist: List<CheckItem>,
    val body: Body?,
    val world: List<WorldItem>,
    val hidden: List<String>,
    val nextIssueLabel: String?,
)

object BriefParser {
    fun parse(json: String): Brief = parse(JSONObject(json))

    fun parse(o: JSONObject): Brief = Brief(
        v = o.int("v") ?: 1,
        issue = o.int("issue"),
        generatedAt = o.str("generated_at"),
        schoolSyncedAt = o.str("school_synced_at"),
        name = o.str("name"),
        readMinutes = o.int("read_minutes"),
        opening = o.str("opening"),
        lead = o.obj("lead")?.let(::lead),
        replies = o.objs("replies").mapNotNull(::reply),
        today = o.objs("today").mapNotNull(::event),
        dial = o.obj("dial")?.let(::dial),
        school = o.objs("school").mapNotNull(::school),
        checklist = o.objs("checklist").mapNotNull(::check),
        body = o.obj("body")?.let(::body),
        world = o.objs("world").mapNotNull(::world),
        hidden = o.strs("hidden"),
        nextIssueLabel = o.str("next_issue_label"),
    )

    private fun action(o: JSONObject?): Action? {
        o ?: return null
        val label = o.str("label") ?: return null
        val url = o.str("url") ?: return null
        return Action(label, url)
    }

    private fun lead(o: JSONObject): Lead? {
        val title = o.str("title") ?: return null
        val p = o.obj("progress")?.let { p ->
            val total = p.int("total") ?: return@let null
            if (total <= 0) null else Progress((p.int("done") ?: 0).coerceIn(0, total), total)
        }
        return Lead(title, o.str("due_iso"), o.str("due_label"), p, o.str("context"), o.str("why"), action(o.obj("action")), o.str("source"))
    }

    private fun reply(o: JSONObject): Reply? {
        val from = o.str("from") ?: return null
        return Reply(o.str("id") ?: from, from, o.str("summary"), o.str("when_label"), o.str("source"), action(o.obj("action")))
    }

    private fun event(o: JSONObject): TodayEvent? {
        val start = o.str("start")?.takeIf { Hhmm.minutes(it) != null } ?: return null
        val title = o.str("title") ?: return null
        return TodayEvent(start, o.str("end")?.takeIf { Hhmm.minutes(it) != null }, title, o.str("detail"))
    }

    private fun dial(o: JSONObject): Dial? {
        val sleep = o.obj("sleep")?.let { s ->
            val a = s.str("start")?.takeIf { Hhmm.minutes(it) != null }
            val b = s.str("end")?.takeIf { Hhmm.minutes(it) != null }
            if (a != null && b != null) Span(a, b) else null
        }
        val day = o.obj("daylight")?.let { d ->
            val a = d.str("sunrise")?.takeIf { Hhmm.minutes(it) != null }
            val b = d.str("sunset")?.takeIf { Hhmm.minutes(it) != null }
            if (a != null && b != null) Daylight(a, b) else null
        }
        return if (sleep == null && day == null) null else Dial(sleep, day)
    }

    private fun school(o: JSONObject): SchoolItem? {
        val title = o.str("title") ?: return null
        val kind = o.str("kind") ?: "announcement"
        val grade = if (kind == "grade") o.int("grade")?.takeIf { it in 0..100 } else null
        return SchoolItem(o.str("id") ?: title, kind, title, o.str("detail"), o.str("source"), grade, o.str("due_iso"))
    }

    private fun check(o: JSONObject): CheckItem? {
        val id = o.str("id") ?: return null
        val label = o.str("label") ?: return null
        return CheckItem(id, o.str("kind") ?: "task", label, o.optBoolean("done", false))
    }

    private fun body(o: JSONObject): Body? {
        val w = o.obj("weather")?.let { Weather(it.int("now_c"), it.int("max_c"), it.str("summary")) }
        val b = Body(o.int("sleep_minutes"), o.int("sleep_score"), o.int("sleep_target_minutes"), o.int("body_battery"), w, o.int("screen_limit_minutes"))
        return if (b == Body(null, null, null, null, null, null)) null else b
    }

    private fun world(o: JSONObject): WorldItem? {
        val title = o.str("title") ?: return null
        val tag = o.str("tag") ?: o.str("field")?.uppercase() ?: ""
        val briefing = o.obj("briefing")?.let { b ->
            val r = Briefing(b.str("title"), b.str("summary"), b.strs("points"), b.str("basis"))
            if (r.summary == null && r.points.isEmpty()) null else r
        }
        return WorldItem(o.str("id") ?: title, o.str("field"), tag, title, o.str("why"), briefing, o.obj("article")?.let(::article))
    }

    private fun article(o: JSONObject): Article? {
        val title = o.str("title") ?: return null
        val blocks = o.arr("blocks")?.let { a -> (0 until a.length()).mapNotNull { block(a.optJSONArray(it)) } }.orEmpty()
        val sources = o.objs("sources").mapNotNull { s ->
            val url = s.str("url")?.takeIf { it.startsWith("https://") || it.startsWith("http://") } ?: return@mapNotNull null
            Source(s.str("title") ?: url, url)
        }
        return Article(title, o.str("dek"), o.int("minutes"), o.str("by"), o.strs("tldr"), blocks, o.str("you"), sources)
    }

    private fun block(a: JSONArray?): Block? {
        a ?: return null
        val kind = a.optString(0, "")
        val text = if (a.isNull(1)) "" else a.optString(1, "")
        return when (kind) {
            "p" -> text.takeIf { it.isNotBlank() }?.let { Block.P(it) }
            "h" -> text.takeIf { it.isNotBlank() }?.let { Block.H(it) }
            "q" -> text.takeIf { it.isNotBlank() }?.let { Block.Q(it) }
            "steps" -> {
                val steps = a.optJSONArray(2)?.let { s -> (0 until s.length()).mapNotNull { i -> s.optString(i, "").takeIf { it.isNotBlank() } } }.orEmpty()
                if (steps.isEmpty()) null else Block.Steps(text, steps)
            }
            "bars" -> {
                val rows = a.optJSONArray(2) ?: return null
                val bars = (0 until rows.length()).mapNotNull { i ->
                    val r = rows.optJSONArray(i) ?: return@mapNotNull null
                    val v = r.optDouble(1, Double.NaN)
                    if (v.isNaN()) return@mapNotNull null
                    Bar(r.optString(0, ""), v, if (r.isNull(2)) "" else r.optString(2, ""), truthy(r.opt(3)))
                }
                if (bars.isEmpty()) null else Block.Bars(text, bars, truthy(a.opt(3)))
            }
            else -> null
        }
    }

    /** JSON true / non-zero number (the design mock uses 1 and 0). */
    private fun truthy(v: Any?): Boolean = when (v) {
        is Boolean -> v
        is Number -> v.toDouble() != 0.0
        else -> false
    }

    // ---- tolerant accessors ----
    private fun JSONObject.str(k: String): String? =
        if (!has(k) || isNull(k)) null else (opt(k) as? String)?.trim()?.takeIf { it.isNotEmpty() }

    private fun JSONObject.int(k: String): Int? {
        if (!has(k) || isNull(k)) return null
        return when (val v = opt(k)) {
            is Number -> v.toDouble().takeIf { !it.isNaN() }?.let { Math.round(it).toInt() }
            is String -> v.trim().toDoubleOrNull()?.let { Math.round(it).toInt() }
            else -> null
        }
    }

    private fun JSONObject.obj(k: String): JSONObject? = if (isNull(k)) null else optJSONObject(k)
    private fun JSONObject.arr(k: String): JSONArray? = if (isNull(k)) null else optJSONArray(k)
    private fun JSONObject.objs(k: String): List<JSONObject> = arr(k)?.let { a -> (0 until a.length()).mapNotNull { a.optJSONObject(it) } }.orEmpty()
    private fun JSONObject.strs(k: String): List<String> =
        arr(k)?.let { a -> (0 until a.length()).mapNotNull { i -> (a.opt(i) as? String)?.trim()?.takeIf { it.isNotEmpty() } } }.orEmpty()
}

/** "HH:MM" helpers for the 24 h dial. */
object Hhmm {
    fun minutes(s: String): Int? {
        val m = Regex("""^(\d{1,2}):(\d{2})$""").find(s.trim()) ?: return null
        val h = m.groupValues[1].toInt(); val mi = m.groupValues[2].toInt()
        if (h > 24 || mi > 59 || (h == 24 && mi != 0)) return null
        return h * 60 + mi
    }

    /** Degrees clockwise from 00:00 at the top. */
    fun angle(minutes: Int): Float = (minutes % 1440) / 1440f * 360f

    /** Clockwise sweep from a to b, wrapping past midnight (sleep 23:40 to 07:00 is 440 minutes). */
    fun sweep(a: Int, b: Int): Int = ((b - a) % 1440 + 1440) % 1440
}
