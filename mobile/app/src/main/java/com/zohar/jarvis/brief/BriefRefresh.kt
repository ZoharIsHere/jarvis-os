package com.zohar.jarvis.brief

import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/*
 * The phone's morning refresh (docs/BRIEF.md section 5.3): realit, weather, calendar, gmail and garmin, each
 * independent. A failing source keeps the PC's values and records a short error in refresh_status; nothing here
 * throws. Network goes only to the hosts named in 5.3.
 * Pure Kotlin: the phone injects OkHttp ([Http]) and the encrypted Garmin state; tests inject fakes.
 */
class BriefRefresh(
    private val http: Http,
    private val garminState: GarminState,
    private val clock: () -> Instant = { Instant.now() },
    private val zone: ZoneId = RefreshUtil.TZ,
    private val gmailFetch: (GmailCreds, ZonedDateTime, ZonedDateTime) -> List<JSONObject> = GmailSource::fetch,
) {
    data class Outcome(val json: String, val status: Map<String, String>, val anyOk: Boolean)

    companion object {
        const val OK = "ok"
        const val NOT_CONFIGURED = "not configured"
        const val NO_CREDS = "no credentials on the phone"
    }

    /** Returns null when the brief has no `refresh` block (an older PC build): nothing to do. */
    fun run(dataJson: String, creds: Creds): Outcome? {
        val b = try { JSONObject(dataJson) } catch (e: Exception) { return null }
        val cfg = b.optJSONObject("refresh") ?: return null
        val now = clock().atZone(zone)
        val day: LocalDate = BriefMerge.forDate(b) ?: now.toLocalDate()
        val ref = RefreshUtil.referenceTime(day, zone)
        val status = LinkedHashMap<String, String>()

        fun step(source: String, block: () -> Unit) {
            status[source] = try {
                block(); BriefMerge.unhide(b, source); OK
            } catch (e: Exception) {
                RefreshUtil.describe(e)
            } catch (e: LinkageError) {
                e.javaClass.simpleName
            }
        }

        // weather first: the calendar uses it for run entries
        var freshWeather: JSONObject? = null
        val wcfg = WeatherConfig.parse(cfg.optJSONObject("weather"))
        if (wcfg == null) status["weather"] = NOT_CONFIGURED
        else step("weather") { freshWeather = WeatherSource.fetch(http, wcfg, day).also { BriefMerge.setWeather(b, it) } }

        var sleepBody: JSONObject? = null
        if (cfg.optBoolean("garmin", false)) {
            val g = creds.garmin
            if (g == null) status["garmin"] = NO_CREDS
            else step("garmin") {
                val d = GarminSource.fetch(http, g, garminState, day, now.toEpochSecond(), zone)
                BriefMerge.setGarmin(b, d)
                sleepBody = b.optJSONObject("body")
            }
        }

        val rcfg = RealitConfig.parse(cfg.optJSONObject("realit"))
        if (rcfg == null) status["realit"] = NOT_CONFIGURED
        else step("realit") { BriefMerge.replaceSchool(b, RealitSource.fetch(http, rcfg, ref)) }

        if (cfg.optBoolean("calendar", false)) {
            if (creds.ics.isEmpty()) status["calendar"] = NO_CREDS
            else step("calendar") {
                val w = freshWeather ?: b.optJSONObject("body")?.optJSONObject("weather")
                BriefMerge.replaceToday(b, CalendarSource.fetch(http, creds.ics, day, w))
            }
        }

        if (cfg.optBoolean("gmail", false)) {
            val m = creds.gmail
            if (m == null) status["gmail"] = NO_CREDS
            else step("gmail") { BriefMerge.replaceReplies(b, gmailFetch(m, now, ref)) }
        }

        val anyOk = status.values.any { it == OK }
        try {
            BriefMerge.applyOpening(b, sleepBody, freshWeather)
        } catch (e: Exception) { /* keep the PC's opening */ }
        BriefMerge.stamp(b, status, if (anyOk) clock() else null, zone)
        return Outcome(b.toString(), status, anyOk)
    }
}
