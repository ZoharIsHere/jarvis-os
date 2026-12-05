package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate

/*
 * Open-Meteo, same request as core/connectors/weather.py, reduced the way compiler.build_weather reduces the
 * snapshot's flat `today` view: {"now_c", "max_c", "summary"} with Python's half-to-even rounding.
 */

data class WeatherConfig(val lat: Double, val lon: Double, val tz: String) {
    companion object {
        fun parse(o: JSONObject?): WeatherConfig? {
            o ?: return null
            val lat = o.optDouble("lat", Double.NaN); val lon = o.optDouble("lon", Double.NaN)
            if (lat.isNaN() || lon.isNaN()) return null
            return WeatherConfig(lat, lon, o.optString("tz", "Asia/Jerusalem").ifBlank { "Asia/Jerusalem" })
        }
    }
}

object WeatherSource {
    const val URL = "https://api.open-meteo.com/v1/forecast"

    val WMO_HE = mapOf(
        0 to "בהיר", 1 to "בהיר ברובו", 2 to "מעונן חלקית", 3 to "מעונן", 45 to "ערפל", 48 to "ערפל", 51 to "טפטוף",
        53 to "טפטוף", 55 to "טפטוף", 56 to "טפטוף קפוא", 57 to "טפטוף קפוא", 61 to "גשם קל", 63 to "גשם", 65 to "גשם כבד",
        66 to "גשם קפוא", 67 to "גשם קפוא", 71 to "שלג קל", 73 to "שלג", 75 to "שלג כבד", 80 to "ממטרים", 81 to "ממטרים",
        82 to "ממטרים עזים", 95 to "סופת רעמים", 96 to "סופת רעמים", 99 to "סופת רעמים",
    )

    fun url(cfg: WeatherConfig): String {
        val params = linkedMapOf(
            "latitude" to cfg.lat.toString(), "longitude" to cfg.lon.toString(), "timezone" to cfg.tz,
            "forecast_days" to "3",
            "current" to "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily" to "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset",
        )
        return URL + "?" + params.entries.joinToString("&") { "${it.key}=${RefreshUtil.q(it.value)}" }
    }

    private fun num(v: Any?): Double? = when (v) {
        null, JSONObject.NULL -> null
        is Number -> v.toDouble()
        is String -> v.replace("%", "").replace(",", ".").trim().toDoubleOrNull()
        else -> null
    }

    private fun at(a: JSONArray?, i: Int): Any? = if (a != null && i < a.length()) a.opt(i) else null

    private fun code(v: Any?): Int? = num(v)?.let { if (it == Math.floor(it)) it.toInt() else null }

    /**
     * Response JSON -> body.weather, or null when neither the current nor the day's high temperature is known.
     * The day is the one matching [forDate] (the connector's flat view uses days[0], which is the same day at 06:30).
     */
    fun parse(json: String, forDate: LocalDate): JSONObject? {
        val d = JSONObject(json)
        val cur = d.optJSONObject("current") ?: JSONObject()
        val daily = d.optJSONObject("daily") ?: JSONObject()
        val times = daily.optJSONArray("time")
        var idx = 0
        if (times != null) for (i in 0 until times.length()) if (times.optString(i) == forDate.toString()) { idx = i; break }
        val hasDay = times != null && times.length() > idx
        val maxC = if (hasDay) num(at(daily.optJSONArray("temperature_2m_max"), idx)) else null
        val daySky = if (hasDay) code(at(daily.optJSONArray("weather_code"), idx))?.let { WMO_HE[it] } else null
        val nowC = num(cur.opt("temperature_2m"))
        if (nowC == null && maxC == null) return null
        val summary = code(cur.opt("weather_code"))?.let { WMO_HE[it] } ?: daySky
        return JSONObject()
            .put("now_c", nowC?.let { RefreshUtil.pyRound(it) } ?: JSONObject.NULL)
            .put("max_c", maxC?.let { RefreshUtil.pyRound(it) } ?: JSONObject.NULL)
            .put("summary", summary ?: JSONObject.NULL)
    }

    fun fetch(http: Http, cfg: WeatherConfig, forDate: LocalDate): JSONObject {
        val r = http.get(url(cfg), mapOf("User-Agent" to RefreshUtil.USER_AGENT))
        return parse(RefreshUtil.requireOk(r), forDate) ?: throw RefreshError("no data")
    }
}
