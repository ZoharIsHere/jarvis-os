package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZonedDateTime

/*
 * How refreshed data replaces the PC's (docs/BRIEF.md section 5.3). Every function edits the raw brief JSON in
 * place and touches only its own source's entries; a source that failed is never passed here, so the PC's values
 * stay. Pure org.json, JVM-testable.
 */
object BriefMerge {
    private val SCHOOL_ORDER = mapOf("test" to 0, "assignment" to 1, "grade" to 2, "change" to 3, "announcement" to 4)
    private val GREETING = Regex("""^(בוקר טוב[^.!?]*[.!?])\s*""")
    const val AUTO_AFTER_HOURS = 2L
    const val AUTO_FROM_HOUR = 5

    private fun objs(a: JSONArray?): List<JSONObject> = a?.let { (0 until it.length()).mapNotNull { i -> it.optJSONObject(i) } }.orEmpty()
    private fun JSONObject.s(k: String): String? = if (!has(k) || isNull(k)) null else optString(k)

    fun forDate(b: JSONObject): LocalDate? = b.s("for_date")?.let { try { LocalDate.parse(it.take(10)) } catch (e: Exception) { null } }

    /** school[]: drop realit tests and changes, add the fresh ones, re-sort like build_school, keep 12. */
    fun replaceSchool(b: JSONObject, realit: List<JSONObject>) {
        val kept = objs(b.optJSONArray("school")).filterNot { it.s("source") == "realit" && it.s("kind") in setOf("test", "change") }
        b.put("school", JSONArray(sortSchool(kept + realit).take(12)))
    }

    /** build_school's order: kind (test, assignment, grade, change, announcement), then due_iso; stable. */
    fun sortSchool(items: List<JSONObject>): List<JSONObject> =
        items.sortedWith(compareBy({ SCHOOL_ORDER[it.s("kind")] ?: 5 }, { it.s("due_iso") ?: "9999" }))

    /** today[]: drop calendar entries, add the fresh ones, sort by (start, title), dedupe like build_today, keep 12. */
    fun replaceToday(b: JSONObject, calendar: List<JSONObject>) {
        val kept = objs(b.optJSONArray("today")).filterNot { it.s("source") == "calendar" }
        val seen = HashSet<Pair<String, String>>()
        val out = (kept + calendar).sortedWith(compareBy({ it.s("start") ?: "" }, { it.s("title") ?: "" }))
            .filter { seen.add((it.s("start") ?: "") to (it.s("title") ?: "")) }
        b.put("today", JSONArray(out.take(12)))
    }

    /** replies[]: fresh gmail first, then the PC's other replies (lemida), keep 6, as build_brief orders them. */
    fun replaceReplies(b: JSONObject, gmail: List<JSONObject>) {
        val kept = objs(b.optJSONArray("replies")).filterNot { it.s("source") == "gmail" }
        b.put("replies", JSONArray((gmail.take(5) + kept).take(6)))
    }

    private fun body(b: JSONObject): JSONObject = b.optJSONObject("body") ?: JSONObject().also { b.put("body", it) }

    fun setWeather(b: JSONObject, weather: JSONObject) { body(b).put("weather", weather) }

    /** body.sleep_*, body.body_battery and dial.sleep from last night's Garmin data. */
    fun setGarmin(b: JSONObject, g: GarminDay, defaultTarget: Int = 480) {
        val body = body(b)
        g.sleepMinutes?.let { body.put("sleep_minutes", it) }
        g.sleepScore?.let { body.put("sleep_score", it) }
        g.bodyBattery?.let { body.put("body_battery", it) }
        if ((g.sleepMinutes != null || g.sleepScore != null) && (!body.has("sleep_target_minutes") || body.isNull("sleep_target_minutes"))) {
            body.put("sleep_target_minutes", defaultTarget)
        }
        if (g.sleepStart != null || g.sleepEnd != null) {
            val dial = b.optJSONObject("dial") ?: JSONObject().also { b.put("dial", it) }
            dial.put("sleep", JSONObject().put("start", g.sleepStart ?: JSONObject.NULL).put("end", g.sleepEnd ?: JSONObject.NULL))
        }
    }

    /** A source the PC had to hide but the phone refreshed is shown again. */
    fun unhide(b: JSONObject, source: String) {
        val h = b.optJSONArray("hidden") ?: return
        b.put("hidden", JSONArray((0 until h.length()).map { h.opt(it) }.filter { it != source }))
    }

    /** compiler.sleep_weather_sentences */
    fun sleepWeatherSentences(body: JSONObject?, weather: JSONObject?): List<String> {
        val parts = ArrayList<String>()
        val sm = body?.takeIf { it.has("sleep_minutes") && !it.isNull("sleep_minutes") }?.optInt("sleep_minutes", 0) ?: 0
        if (sm != 0) {
            val score = body?.takeIf { it.has("sleep_score") && !it.isNull("sleep_score") }?.opt("sleep_score")
            parts += "ישנת ${RefreshUtil.durationHe(sm)}" + (if (score != null) ", עם ציון שינה $score." else ".")
        }
        if (weather != null && weather.has("now_c") && !weather.isNull("now_c")) {
            val summary = weather.s("summary")?.takeIf { it.isNotEmpty() }
            parts += "בחוץ ${weather.opt("now_c")} מעלות" + (if (summary != null) ", $summary." else ".")
        }
        return parts
    }

    /**
     * Inserts the sleep and weather sentences right after the greeting sentence ("בוקר טוב, <name>."), or in front
     * when the opening does not start with one. The PC's own opening is kept in `opening_base`, so a second
     * refresh replaces the sentences instead of stacking them. Only freshly refreshed values are used: the PC's
     * sleep and weather are stale by design.
     */
    fun applyOpening(b: JSONObject, sleepBody: JSONObject?, weather: JSONObject?) {
        val base = b.s("opening_base") ?: b.s("opening") ?: ""
        if (!b.has("opening_base")) b.put("opening_base", base)
        val add = sleepWeatherSentences(sleepBody, weather)
        if (add.isEmpty()) { b.put("opening", base); return }
        val m = GREETING.find(base)
        val text = if (m != null) {
            listOf(m.groupValues[1]) + add + listOf(base.substring(m.range.last + 1).trim())
        } else {
            add + listOf(base.trim())
        }
        b.put("opening", text.filter { it.isNotEmpty() }.joinToString(" "))
    }

    /** §5.3 app-open rule, plus: only on the morning the issue is for (no refresh of tomorrow's issue at 20:00). */
    fun shouldAutoRefresh(b: JSONObject, now: ZonedDateTime): Boolean {
        if (b.optJSONObject("refresh") == null) return false
        val fd = forDate(b)
        if (fd != null && fd != now.toLocalDate()) return false
        if (now.hour < AUTO_FROM_HOUR) return false
        val at = b.s("refreshed_at")?.let { BriefCodec.parseInstant(it) } ?: return true
        return Duration.between(at, now.toInstant()).toHours() >= AUTO_AFTER_HOURS
    }

    /** The worker's run: the issue must be for today (or carry no for_date) and have a refresh block. */
    fun refreshable(b: JSONObject, today: LocalDate): Boolean {
        if (b.optJSONObject("refresh") == null) return false
        val fd = forDate(b)
        return fd == null || fd == today
    }

    /** When the drop holds the same PC build as the cache and the cache was refreshed, keep the refreshed cache. */
    fun keepCached(cachedJson: String?, fresh: JSONObject): Boolean {
        val c = try { JSONObject(cachedJson ?: return false) } catch (e: Exception) { return false }
        if (c.s("refreshed_at") == null) return false
        return c.opt("issue")?.toString() == fresh.opt("issue")?.toString() && c.s("generated_at") == fresh.s("generated_at")
    }

    fun stamp(b: JSONObject, status: Map<String, String>, refreshedAt: Instant?, zone: java.time.ZoneId) {
        val st = JSONObject(); status.forEach { (k, v) -> st.put(k, v) }
        b.put("refresh_status", st)
        if (refreshedAt != null) b.put("refreshed_at", RefreshUtil.isoSeconds(refreshedAt.atZone(zone)))
    }
}
