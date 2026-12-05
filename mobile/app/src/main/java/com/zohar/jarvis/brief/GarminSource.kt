package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Base64

/*
 * Garmin Connect with the PC's DI access token (creds.sync garmin = {"di_token": <JWT>, "exp": <unix s>}).
 * The PC is the only device that ever refreshes Garmin tokens; the phone only reads with the token it was given
 * and reports "token expired" once `exp` has passed. Requests mirror garminconnect 0.3.21 (read, not vendored):
 * client/transport.py _native_headers + Bearer DI token, and the api/base.py endpoints for
 * get_sleep_data (dailySleepData/{displayName}) and get_body_battery (bodyBattery/reports/daily), with the display
 * name from /userprofile-service/socialProfile, cached on the phone.
 */

/** Where the phone keeps what it learns at refresh time (encrypted on the phone, in memory in tests). */
interface GarminState {
    fun displayName(): String?
    fun saveDisplayName(name: String)
}

data class GarminDay(
    val sleepMinutes: Int?, val sleepScore: Int?, val sleepStart: String?, val sleepEnd: String?, val bodyBattery: Int?,
) {
    val empty get() = sleepMinutes == null && sleepScore == null && bodyBattery == null && sleepStart == null
}

object GarminSource {
    const val BASE = "https://connectapi.garmin.com"

    /** garminconnect 0.3.21 client/constants.py + transport._native_headers. */
    const val NATIVE_API_USER_AGENT = "GCM-Android-5.23"
    const val NATIVE_X_GARMIN_USER_AGENT =
        "com.garmin.android.apps.connectmobile/5.23; ; Google/sdk_gphone64_arm64/google; Android/33; Dalvik/2.1.0"

    fun headers(diToken: String): Map<String, String> = linkedMapOf(
        "User-Agent" to NATIVE_API_USER_AGENT,
        "X-Garmin-User-Agent" to NATIVE_X_GARMIN_USER_AGENT,
        "X-Garmin-Paired-App-Version" to "10861",
        "X-Garmin-Client-Platform" to "Android",
        "X-App-Ver" to "10861",
        "X-Lang" to "en",
        "X-GCExperience" to "GC5",
        "Accept-Language" to "en-US,en;q=0.9",
        "Authorization" to "Bearer $diToken",
        "Accept" to "application/json",
    )

    /** The JWT's `exp` claim (used only when creds.sync carried no `exp`). */
    fun jwtExp(token: String): Long? = try {
        val seg = token.split('.')[1]
        JSONObject(String(Base64.getUrlDecoder().decode(seg.trimEnd('=')), Charsets.UTF_8)).let { o ->
            if (o.has("exp") && !o.isNull("exp")) o.getDouble("exp").toLong() else null
        }
    } catch (e: Exception) { null }

    /** _ts_hhmm: the GMT key is real UTC epoch ms; the Local key is wall clock encoded as if UTC. */
    fun tsHhmm(dto: JSONObject, gmtKey: String, localKey: String, zone: ZoneId): String? {
        val g = dto.optLong(gmtKey, 0L)
        if (g != 0L) return RefreshUtil.hhmm(Instant.ofEpochMilli(g).atZone(zone))
        val l = dto.optLong(localKey, 0L)
        if (l != 0L) return RefreshUtil.hhmm(Instant.ofEpochMilli(l).atZone(ZoneOffset.UTC))
        return null
    }

    private fun num(o: JSONObject?, k: String): Double? =
        if (o == null || !o.has(k) || o.isNull(k)) null else (o.opt(k) as? Number)?.toDouble() ?: o.optString(k).toDoubleOrNull()

    /**
     * Body battery from get_body_battery's entry for the day, in the PC's order of preference (at_wake, now, high):
     * the level at the first sample at or after the sleep end, else the latest sample, else the day's maximum.
     * Samples are [timestamp ms, level] pairs; the descriptor list, when present, says which index is which.
     */
    fun bodyBattery(report: JSONArray?, day: LocalDate, sleepEndMs: Long?): Int? {
        report ?: return null
        val entries = (0 until report.length()).mapNotNull { report.optJSONObject(it) }
        val e = entries.firstOrNull { it.optString("date") == day.toString() } ?: entries.firstOrNull() ?: return null
        var tsIdx = 0; var lvlIdx = 1
        e.optJSONArray("bodyBatteryValueDescriptorDTOList")?.let { d ->
            for (i in 0 until d.length()) {
                val o = d.optJSONObject(i) ?: continue
                val idx = o.optInt("bodyBatteryValueDescriptorIndex", -1)
                when (o.optString("bodyBatteryValueDescriptorKey")) {
                    "timestamp" -> if (idx >= 0) tsIdx = idx
                    "bodyBatteryLevel" -> if (idx >= 0) lvlIdx = idx
                }
            }
        }
        val samples = e.optJSONArray("bodyBatteryValuesArray")?.let { a ->
            (0 until a.length()).mapNotNull { i ->
                val s = a.optJSONArray(i) ?: return@mapNotNull null
                val ts = (s.opt(tsIdx) as? Number)?.toLong() ?: return@mapNotNull null
                val lvl = (s.opt(lvlIdx) as? Number)?.toDouble() ?: return@mapNotNull null
                ts to lvl
            }
        }.orEmpty().sortedBy { it.first }
        if (samples.isEmpty()) return null
        val atWake = sleepEndMs?.let { end -> samples.firstOrNull { it.first >= end } }
        val v = atWake?.second ?: samples.last().second
        return RefreshUtil.pyRound(v)
    }

    /** GarminConnector._collect (sleep) reduced the way compiler.build_body/build_dial use it, plus body battery. */
    fun parse(sleepJson: JSONObject?, bbReport: JSONArray?, day: LocalDate, zone: ZoneId): GarminDay {
        val d = sleepJson?.optJSONObject("dailySleepDTO")
        var minutes: Int? = null; var score: Int? = null; var start: String? = null; var end: String? = null
        var endMs: Long? = null
        if (d != null && d.length() > 0) {
            val secs = num(d, "sleepTimeSeconds") ?: 0.0
            minutes = (if (secs != 0.0) RefreshUtil.pyRound(secs / 60.0) else null)?.takeIf { it != 0 }
            score = num(d.optJSONObject("sleepScores")?.optJSONObject("overall"), "value")?.let { RefreshUtil.pyRound(it) }
            start = tsHhmm(d, "sleepStartTimestampGMT", "sleepStartTimestampLocal", zone)
            end = tsHhmm(d, "sleepEndTimestampGMT", "sleepEndTimestampLocal", zone)
            endMs = d.optLong("sleepEndTimestampGMT", 0L).takeIf { it != 0L }
        }
        return GarminDay(minutes, score, start, end, bodyBattery(bbReport, day, endMs))
    }

    /** Never refreshes a token: expired or rejected tokens are reported and wait for the PC's next creds.sync. */
    fun fetch(http: Http, creds: GarminCreds, state: GarminState, day: LocalDate, nowS: Long, zone: ZoneId): GarminDay {
        val token = creds.diToken ?: throw RefreshError("unsupported token format")
        val exp = creds.exp ?: jwtExp(token)
        if (exp == null || exp <= nowS) throw RefreshError("token expired")
        val h = headers(token)
        fun get(path: String): String? {
            val r = http.get(BASE + path, h)
            if (r.code == 401 || r.code == 403) throw RefreshError("token rejected")
            if (r.code == 429) throw RefreshError("Garmin rate-limited (429)")
            if (r.code == 204) return null
            return RefreshUtil.requireOk(r).trim()
        }
        val name = state.displayName() ?: run {
            val prof = get("/userprofile-service/socialProfile")?.takeIf { it.startsWith("{") }?.let { JSONObject(it) }
            val n = prof?.optString("displayName")?.takeIf { it.isNotBlank() && it != "null" } ?: throw RefreshError("no Garmin display name")
            state.saveDisplayName(n)
            n
        }
        val who = RefreshUtil.q(name)
        // Each call is independent, like GarminConnector._safe: one failing endpoint does not hide the other.
        var firstError: Exception? = null
        val sleep = try {
            get("/wellness-service/wellness/dailySleepData/$who?date=$day&nonSleepBufferMinutes=60")?.takeIf { it.startsWith("{") }?.let { JSONObject(it) }
        } catch (e: Exception) { firstError = e; null }
        val bb = try {
            get("/wellness-service/wellness/bodyBattery/reports/daily?startDate=$day&endDate=$day")?.takeIf { it.startsWith("[") }?.let { JSONArray(it) }
        } catch (e: Exception) { firstError = firstError ?: e; null }
        val out = parse(sleep, bb, day, zone)
        if (out.empty) throw firstError ?: RefreshError("no data for $day")
        return out
    }
}
