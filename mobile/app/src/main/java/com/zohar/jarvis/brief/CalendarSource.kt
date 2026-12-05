package com.zohar.jarvis.brief

import org.json.JSONObject
import java.time.DayOfWeek
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.temporal.ChronoUnit
import java.time.temporal.TemporalAdjusters
import java.util.Locale

/*
 * Google Calendar secret ICS addresses -> today[] entries for for_date. A small RFC 5545 reader that covers what
 * Google exports: VEVENT with DTSTART/DTEND/DURATION (TZID, UTC "Z", floating = Israel time, VALUE=DATE),
 * RRULE FREQ=DAILY/WEEKLY (INTERVAL, BYDAY, UNTIL, COUNT, WKST) plus simple MONTHLY/YEARLY, RDATE, EXDATE and
 * RECURRENCE-ID overrides. Output mirrors CalendarConnector.brief_view + compiler.build_today (calendar part),
 * tagged "source": "calendar" so the merge can replace exactly these entries.
 */

/** One concrete occurrence, in the calendar's zone (Asia/Jerusalem). */
data class CalOccurrence(val title: String, val start: ZonedDateTime, val end: ZonedDateTime, val allDay: Boolean, val location: String?)

object Ics {
    data class Prop(val name: String, val params: Map<String, String>, val value: String)

    /** A DTSTART-like value: a date (all-day) or a date-time in a zone. */
    data class When(val date: LocalDate?, val dateTime: ZonedDateTime?) {
        val isDate get() = date != null
    }

    data class Rule(
        val freq: String, val interval: Int, val until: When?, val count: Int?,
        val byDay: List<Pair<Int, DayOfWeek>>, val byMonthDay: List<Int>, val wkst: DayOfWeek,
    )

    data class Event(
        val uid: String?, val summary: String, val location: String?, val start: When, val end: When?,
        val duration: Duration?, val durationDays: Long?, val rule: Rule?, val rdates: List<When>, val exdates: List<When>,
        val recurrenceId: When?, val cancelled: Boolean,
    )

    private val DAYS = mapOf("MO" to DayOfWeek.MONDAY, "TU" to DayOfWeek.TUESDAY, "WE" to DayOfWeek.WEDNESDAY,
        "TH" to DayOfWeek.THURSDAY, "FR" to DayOfWeek.FRIDAY, "SA" to DayOfWeek.SATURDAY, "SU" to DayOfWeek.SUNDAY)

    fun unfold(text: String): List<String> {
        val out = ArrayList<String>()
        for (raw in text.split("\r\n", "\n", "\r")) {
            if ((raw.startsWith(" ") || raw.startsWith("\t")) && out.isNotEmpty()) out[out.size - 1] = out.last() + raw.substring(1)
            else out += raw
        }
        return out.filter { it.isNotEmpty() }
    }

    fun prop(line: String): Prop? {
        var inQ = false
        var colon = -1
        for (i in line.indices) {
            val c = line[i]
            if (c == '"') inQ = !inQ else if (c == ':' && !inQ) { colon = i; break }
        }
        if (colon < 0) return null
        val head = line.substring(0, colon)
        val parts = ArrayList<String>(); val sb = StringBuilder(); inQ = false
        for (c in head) {
            if (c == '"') { inQ = !inQ; continue }
            if (c == ';' && !inQ) { parts += sb.toString(); sb.clear() } else sb.append(c)
        }
        parts += sb.toString()
        val params = HashMap<String, String>()
        for (p in parts.drop(1)) {
            val eq = p.indexOf('=')
            if (eq > 0) params[p.substring(0, eq).uppercase(Locale.ROOT)] = p.substring(eq + 1)
        }
        return Prop(parts[0].uppercase(Locale.ROOT), params, line.substring(colon + 1))
    }

    fun text(v: String): String {
        val sb = StringBuilder(); var i = 0
        while (i < v.length) {
            val c = v[i]
            if (c == '\\' && i + 1 < v.length) {
                when (val n = v[i + 1]) { 'n', 'N' -> sb.append('\n'); else -> sb.append(n) }
                i += 2
            } else { sb.append(c); i++ }
        }
        return sb.toString()
    }

    fun zoneOf(tzid: String?, fallback: ZoneId): ZoneId {
        if (tzid.isNullOrBlank()) return fallback
        return try { ZoneId.of(tzid.trim()) } catch (e: Exception) { fallback }
    }

    /** One value: 20261205, 20261205T090000Z, 20261205T090000 (+TZID or floating = [floating]). */
    fun parseWhen(v: String, params: Map<String, String>, floating: ZoneId): When? {
        val s = v.trim()
        return try {
            if (params["VALUE"] == "DATE" || (s.length == 8 && s.all { it.isDigit() })) {
                When(LocalDate.of(s.substring(0, 4).toInt(), s.substring(4, 6).toInt(), s.substring(6, 8).toInt()), null)
            } else {
                val d = LocalDate.of(s.substring(0, 4).toInt(), s.substring(4, 6).toInt(), s.substring(6, 8).toInt())
                val t = LocalTime.of(s.substring(9, 11).toInt(), s.substring(11, 13).toInt(), if (s.length >= 15) s.substring(13, 15).toInt() else 0)
                val zone = if (s.endsWith("Z")) ZoneOffset.UTC else zoneOf(params["TZID"], floating)
                When(null, ZonedDateTime.of(d, t, zone))
            }
        } catch (e: Exception) { null }
    }

    fun parseList(v: String, params: Map<String, String>, floating: ZoneId): List<When> =
        v.split(',').mapNotNull { it.trim().takeIf { s -> s.isNotEmpty() }?.let { s -> parseWhen(s, params, floating) } }

    /** RFC 5545 DURATION (P1D, PT1H30M, P1W, -PT5M). Returns (whole days, time part). */
    fun parseDuration(v: String): Pair<Long, Duration>? {
        val m = Regex("""^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$""").find(v.trim()) ?: return null
        val sign = if (m.groupValues[1] == "-") -1L else 1L
        fun g(i: Int) = m.groupValues[i].toLongOrNull() ?: 0L
        val days = (g(2) * 7 + g(3)) * sign
        val time = Duration.ofHours(g(4)).plusMinutes(g(5)).plusSeconds(g(6)).multipliedBy(sign)
        return days to time
    }

    fun parseRule(v: String, floating: ZoneId): Rule? {
        val kv = v.split(';').mapNotNull { p -> p.indexOf('=').takeIf { it > 0 }?.let { p.substring(0, it).uppercase(Locale.ROOT) to p.substring(it + 1) } }.toMap()
        val freq = kv["FREQ"]?.uppercase(Locale.ROOT) ?: return null
        val byDay = kv["BYDAY"]?.split(',')?.mapNotNull { d ->
            val m = Regex("""^([+-]?\d{1,2})?([A-Za-z]{2})$""").find(d.trim()) ?: return@mapNotNull null
            val day = DAYS[m.groupValues[2].uppercase(Locale.ROOT)] ?: return@mapNotNull null
            (m.groupValues[1].toIntOrNull() ?: 0) to day
        }.orEmpty()
        return Rule(
            freq = freq,
            interval = kv["INTERVAL"]?.toIntOrNull()?.coerceAtLeast(1) ?: 1,
            until = kv["UNTIL"]?.let { parseWhen(it, emptyMap(), floating) },
            count = kv["COUNT"]?.toIntOrNull(),
            byDay = byDay,
            byMonthDay = kv["BYMONTHDAY"]?.split(',')?.mapNotNull { it.trim().toIntOrNull() }.orEmpty(),
            wkst = kv["WKST"]?.let { DAYS[it.uppercase(Locale.ROOT)] } ?: DayOfWeek.MONDAY,
        )
    }

    fun parse(text: String, floating: ZoneId): List<Event> {
        val out = ArrayList<Event>()
        var cur: MutableList<Prop>? = null
        var depth = 0  // nested components inside a VEVENT (VALARM) are skipped
        for (line in unfold(text)) {
            val p = prop(line) ?: continue
            if (p.name == "BEGIN") {
                if (p.value.equals("VEVENT", true) && cur == null) { cur = ArrayList(); depth = 0 } else if (cur != null) depth++
                continue
            }
            if (p.name == "END") {
                if (cur != null && depth > 0) { depth--; continue }
                if (p.value.equals("VEVENT", true) && cur != null) { build(cur, floating)?.let { out += it }; cur = null }
                continue
            }
            if (cur != null && depth == 0) cur += p
        }
        return out
    }

    private fun build(props: List<Prop>, floating: ZoneId): Event? {
        fun one(n: String) = props.firstOrNull { it.name == n }
        val ds = one("DTSTART") ?: return null
        val start = parseWhen(ds.value, ds.params, floating) ?: return null
        val dur = one("DURATION")?.let { parseDuration(it.value) }
        return Event(
            uid = one("UID")?.value,
            summary = one("SUMMARY")?.let { text(it.value) } ?: "",
            location = one("LOCATION")?.let { text(it.value) },
            start = start,
            end = one("DTEND")?.let { parseWhen(it.value, it.params, floating) },
            duration = dur?.second, durationDays = dur?.first,
            rule = one("RRULE")?.let { parseRule(it.value, floating) },
            rdates = props.filter { it.name == "RDATE" }.flatMap { parseList(it.value, it.params, floating) },
            exdates = props.filter { it.name == "EXDATE" }.flatMap { parseList(it.value, it.params, floating) },
            recurrenceId = one("RECURRENCE-ID")?.let { parseWhen(it.value, it.params, floating) },
            cancelled = one("STATUS")?.value?.trim()?.equals("CANCELLED", true) == true,
        )
    }
}

object CalendarSource {
    private const val MAX_ITER = 50_000
    private val RUN_WORDS = listOf("ריצה", "run", "אימון", "אופניים")

    /** Occurrence starts of [e] (as local date-times in its own zone, or dates) that begin before [until]. */
    private fun starts(e: Ics.Event, rangeEndLocal: LocalDateTime, zone: ZoneId): List<Ics.When> {
        val s = e.start
        val rule = e.rule
        val out = ArrayList<Ics.When>()
        val baseDate = s.date ?: s.dateTime!!.toLocalDate()
        val time = s.dateTime?.toLocalTime()
        val evZone = s.dateTime?.zone ?: zone
        fun mk(d: LocalDate): Ics.When = if (s.isDate) Ics.When(d, null) else Ics.When(null, ZonedDateTime.of(d, time!!, evZone))
        fun beyondRange(d: LocalDate) = d.atTime(time ?: LocalTime.MIN).isAfter(rangeEndLocal.plusDays(1))
        fun afterUntil(w: Ics.When): Boolean {
            val u = rule?.until ?: return false
            return when {
                u.isDate && w.isDate -> w.date!!.isAfter(u.date)
                // a DATE UNTIL on a timed series means that day's 00:00 (dateutil, as recurring_ical_events uses it)
                u.isDate -> w.dateTime!!.toLocalDateTime().isAfter(u.date!!.atStartOfDay())
                w.isDate -> w.date!!.isAfter(u.dateTime!!.withZoneSameInstant(zone).toLocalDate())
                else -> w.dateTime!!.toInstant().isAfter(u.dateTime!!.toInstant())
            }
        }
        out += s
        if (rule != null) {
            var count = 1
            var iter = 0
            fun emit(d: LocalDate): Boolean {  // false = stop
                if (d.isBefore(baseDate) || d == baseDate) return true
                val w = mk(d)
                if (afterUntil(w)) return false
                if (rule.count != null && count >= rule.count) return false
                if (beyondRange(d)) return false
                out += w; count++
                return true
            }
            when (rule.freq) {
                "DAILY" -> {
                    var d = baseDate
                    while (iter++ < MAX_ITER) {
                        d = d.plusDays(rule.interval.toLong())
                        if (rule.byDay.isNotEmpty() && rule.byDay.none { it.second == d.dayOfWeek }) {
                            if (beyondRange(d) || (rule.until != null && afterUntil(mk(d)))) break
                            continue
                        }
                        if (!emit(d)) break
                    }
                }
                "WEEKLY" -> {
                    val days = (rule.byDay.map { it.second }.ifEmpty { listOf(baseDate.dayOfWeek) }).distinct()
                    var weekStart = baseDate.with(TemporalAdjusters.previousOrSame(rule.wkst))
                    var stop = false
                    while (!stop && iter++ < MAX_ITER) {
                        val inWeek = days.map { dw -> weekStart.with(TemporalAdjusters.nextOrSame(dw)) }.sorted()
                        for (d in inWeek) if (!emit(d)) { stop = true; break }
                        weekStart = weekStart.plusWeeks(rule.interval.toLong())
                        if (beyondRange(weekStart)) break
                    }
                }
                "MONTHLY" -> {
                    var month = baseDate.withDayOfMonth(1)
                    var stop = false
                    while (!stop && iter++ < MAX_ITER) {
                        val cands = monthDays(month, rule, baseDate)
                        for (d in cands) if (!emit(d)) { stop = true; break }
                        month = month.plusMonths(rule.interval.toLong())
                        if (beyondRange(month)) break
                    }
                }
                "YEARLY" -> {
                    var y = baseDate.year
                    while (iter++ < MAX_ITER) {
                        y += rule.interval
                        val d = try { LocalDate.of(y, baseDate.month, baseDate.dayOfMonth) } catch (e: Exception) { continue }
                        if (!emit(d)) break
                    }
                }
            }
        }
        out += e.rdates
        return out
    }

    /** MONTHLY candidates: BYMONTHDAY (negative from the end), BYDAY with optional ordinal (2TU, -1FR), else DTSTART's day. */
    private fun monthDays(month: LocalDate, rule: Ics.Rule, base: LocalDate): List<LocalDate> {
        val len = month.lengthOfMonth()
        val out = ArrayList<LocalDate>()
        if (rule.byMonthDay.isNotEmpty()) {
            for (md in rule.byMonthDay) {
                val day = if (md > 0) md else len + md + 1
                if (day in 1..len) out += month.withDayOfMonth(day)
            }
        } else if (rule.byDay.isNotEmpty()) {
            for ((n, dw) in rule.byDay) {
                val all = (1..len).map { month.withDayOfMonth(it) }.filter { it.dayOfWeek == dw }
                when {
                    n == 0 -> out += all
                    n > 0 && n <= all.size -> out += all[n - 1]
                    n < 0 && -n <= all.size -> out += all[all.size + n]
                }
            }
        } else if (base.dayOfMonth <= len) {
            out += month.withDayOfMonth(base.dayOfMonth)
        }
        return out.distinct().sorted()
    }

    private fun sameInstance(a: Ics.When, b: Ics.When, zone: ZoneId): Boolean = when {
        a.isDate && b.isDate -> a.date == b.date
        a.isDate -> b.dateTime!!.withZoneSameInstant(zone).toLocalDate() == a.date
        b.isDate -> a.dateTime!!.withZoneSameInstant(zone).toLocalDate() == b.date
        else -> a.dateTime!!.toInstant() == b.dateTime!!.toInstant()
    }

    private fun occurrence(e: Ics.Event, s: Ics.When, zone: ZoneId): CalOccurrence {
        val title = RefreshUtil.clip(e.summary, 120)
        val loc = e.location?.let { RefreshUtil.clip(it, 80) }?.ifEmpty { null }
        if (s.isDate) {
            val st = s.date!!.atStartOfDay(zone)
            val span = when {
                e.end?.date != null -> ChronoUnit.DAYS.between(e.start.date, e.end.date)
                e.durationDays != null -> maxOf(e.durationDays, 0L)
                else -> 1L
            }
            return CalOccurrence(title, st, st.plusDays(span), true, loc)
        }
        val local = s.dateTime!!
        // Wall-clock span of the master (Python adds a timedelta to an aware datetime: wall-clock arithmetic).
        val endLocal = when {
            e.end?.dateTime != null -> {
                val span = Duration.between(e.start.dateTime!!.toLocalDateTime(), e.end.dateTime.withZoneSameInstant(e.start.dateTime.zone).toLocalDateTime())
                local.toLocalDateTime().plus(span).atZone(local.zone)
            }
            e.end?.date != null -> e.end.date.atStartOfDay(local.zone)
            e.duration != null || e.durationDays != null -> local.toLocalDateTime().plusDays(e.durationDays ?: 0).plus(e.duration ?: Duration.ZERO).atZone(local.zone)
            else -> local
        }
        return CalOccurrence(title, local.withZoneSameInstant(zone), endLocal.withZoneSameInstant(zone), false, loc)
    }

    /** All occurrences overlapping [day 00:00, next day 00:00) in [zone]. */
    fun occurrencesOn(events: List<Ics.Event>, day: LocalDate, zone: ZoneId = RefreshUtil.TZ): List<CalOccurrence> {
        val d0 = day.atStartOfDay(zone); val d1 = d0.plusDays(1)
        val overrides = events.filter { it.recurrenceId != null && it.uid != null }
        val out = ArrayList<CalOccurrence>()
        for (e in events) {
            if (e.recurrenceId != null) {
                if (!e.cancelled) out += occurrence(e, e.start, zone)
                continue
            }
            val mine = overrides.filter { it.uid == e.uid }
            for (s in starts(e, d1.toLocalDateTime(), zone)) {
                if (e.exdates.any { sameInstance(it, s, zone) }) continue
                if (mine.any { sameInstance(it.recurrenceId!!, s, zone) }) continue
                if (e.cancelled) continue
                out += occurrence(e, s, zone)
            }
        }
        return out.filter { o -> o.end.isAfter(d0) && o.start.isBefore(d1) && (o.end.isAfter(o.start) || !o.start.isBefore(d0)) }
            .distinct().sortedBy { it.start.toInstant() }
    }

    /**
     * CalendarConnector.brief_view()["today"] + compiler.build_today (calendar part, same-day branch):
     * all-day first as 00:00 to 23:59 "כל היום", then timed by start; runs get the weather in `detail`.
     */
    fun todayItems(occ: List<CalOccurrence>, weather: JSONObject?): List<JSONObject> {
        val rows = occ.map { o -> Triple(if (o.allDay) null else RefreshUtil.hhmm(o.start), if (o.allDay) null else RefreshUtil.hhmm(o.end), o) }
            .sortedWith(compareBy({ it.first != null }, { it.first ?: "" }))
        val nowC = weather?.let { if (it.isNull("now_c")) null else it.opt("now_c") }
        val summary = weather?.optString("summary", "")?.takeIf { weather.has("summary") && !weather.isNull("summary") && it.isNotEmpty() }
        return rows.map { (start, end, o) ->
            val title = RefreshUtil.clean(o.title, 80).ifEmpty { "אירוע" }
            val j = JSONObject().put("title", title).put("source", "calendar")
            if (start == null) {
                j.put("start", "00:00").put("end", "23:59").put("detail", "כל היום")
            } else {
                val low = title.lowercase(Locale.ROOT)
                val detail = if (nowC != null && summary != null && RUN_WORDS.any { low.contains(it) }) "$nowC°, $summary" else null
                j.put("start", start).put("end", end ?: JSONObject.NULL).put("detail", detail ?: JSONObject.NULL)
            }
            j
        }
    }

    /** Fetches every ICS address; any failure fails the source (as the PC connector does). Errors never carry URLs. */
    fun fetch(http: Http, urls: List<String>, day: LocalDate, weather: JSONObject?): List<JSONObject> {
        if (urls.isEmpty()) throw RefreshError("no calendar address")
        val events = ArrayList<Ics.Event>()
        for (u in urls) {
            val r = http.get(u, mapOf("User-Agent" to RefreshUtil.USER_AGENT))
            val body = RefreshUtil.requireOk(r)
            try { events += Ics.parse(body, RefreshUtil.TZ) } catch (e: Exception) { /* unreadable calendar: skipped, like the PC */ }
        }
        return todayItems(occurrencesOn(events, day), weather)
    }
}
