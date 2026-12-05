package com.zohar.jarvis.brief

import java.io.IOException
import java.math.BigDecimal
import java.math.RoundingMode
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/*
 * Shared helpers for the 06:30 refresh (docs/BRIEF.md section 5.3). Pure Kotlin, no Android imports, so every
 * source parser and the merge rules run in JVM unit tests. Ports of the small Python helpers the PC uses
 * (core/connectors/_util.py, core/briefing/compiler.py) live here so ids and strings come out identical.
 */

/** Minimal HTTP seam: OkHttp on the phone ([OkHttpFetcher]), a fake in tests. */
interface Http {
    fun get(url: String, headers: Map<String, String> = emptyMap()): HttpResp
    fun post(url: String, headers: Map<String, String>, body: ByteArray, contentType: String): HttpResp
}

data class HttpResp(val code: Int, val body: String) {
    val ok: Boolean get() = code in 200..299
}

/** A short, human-readable failure that is safe to store in refresh_status (never a URL, token or address). */
class RefreshError(message: String) : Exception(message)

class HttpStatusError(val code: Int) : Exception("HTTP $code")

object RefreshUtil {
    val TZ: ZoneId = ZoneId.of("Asia/Jerusalem")
    const val USER_AGENT = "JARVIS-OS/1.0 (+personal assistant)"

    /** Python's \s on str is Unicode-aware; (?U) makes Java's match the same set. */
    private val WS = Regex("(?U)\\s+")
    private val BAD_CHARS = Regex("""[/\\*_#`~|<>]""")

    /** U.describe_http_error: status, timeout or network error. Unknown exceptions give only their class name,
     *  never their message (messages can carry URLs with secrets, e.g. a private ICS address). */
    fun describe(e: Throwable): String = when (e) {
        is RefreshError -> e.message ?: "failed"
        is HttpStatusError -> "HTTP ${e.code}"
        is SocketTimeoutException -> "timed out"
        is IOException -> "network error"
        else -> e.javaClass.simpleName
    }

    fun requireOk(r: HttpResp): String {
        if (!r.ok) throw HttpStatusError(r.code)
        return r.body
    }

    /** Python len()/slicing count code points; Hebrew is BMP but emoji in titles are not. */
    private fun cpLen(s: String) = s.codePointCount(0, s.length)
    private fun cpTake(s: String, n: Int) = s.substring(0, s.offsetByCodePoints(0, n.coerceAtMost(cpLen(s))))

    /** U.clip: collapse whitespace, cut to n code points with an ellipsis. */
    fun clip(text: Any?, n: Int = 200): String {
        val s = WS.replace(text?.toString().orEmpty(), " ").trim()
        return if (cpLen(s) <= n) s else cpTake(s, n - 1) + "…"
    }

    /** compiler.clean: Hebrew-safe single line, no slashes or markdown markers. */
    fun clean(text: Any?, limit: Int = 200): String {
        var s = BAD_CHARS.replace(text?.toString().orEmpty(), " ")
        s = WS.replace(s, " ").trim()
        return if (cpLen(s) <= limit) s else cpTake(s, limit - 1).trimEnd() + "…"
    }

    /** U.stable_id / compiler._hid: prefix + ":" + sha1("|".join(str(p)))[:10]. Python str(None) is "None". */
    fun stableId(prefix: String, vararg parts: Any?): String {
        val joined = parts.joinToString("|") { pyStr(it) }
        val h = MessageDigest.getInstance("SHA-1").digest(joined.toByteArray(Charsets.UTF_8))
        return prefix + ":" + h.joinToString("") { "%02x".format(it) }.substring(0, 10)
    }

    fun pyStr(v: Any?): String = when (v) {
        null -> "None"
        is Boolean -> if (v) "True" else "False"
        else -> v.toString()
    }

    /** Python 3 round(x): half to even. */
    fun pyRound(x: Double): Int = BigDecimal(x).setScale(0, RoundingMode.HALF_EVEN).toInt()

    fun sha256Hex(b: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    private val ISO_SECONDS = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss")
    private val ISO_MINUTES = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm")

    private fun offset(z: ZonedDateTime): String {
        val total = z.offset.totalSeconds
        val sign = if (total < 0) "-" else "+"
        val a = kotlin.math.abs(total)
        return "%s%02d:%02d".format(sign, a / 3600, (a % 3600) / 60)
    }

    /** datetime.isoformat(timespec="seconds") for an aware datetime: always "+HH:MM", never "Z". */
    fun isoSeconds(z: ZonedDateTime): String = z.format(ISO_SECONDS) + offset(z)

    /** datetime.isoformat(timespec="minutes"). */
    fun isoMinutes(z: ZonedDateTime): String = z.format(ISO_MINUTES) + offset(z)

    fun hhmm(z: ZonedDateTime): String = "%02d:%02d".format(z.hour, z.minute)

    /** compiler._parse_iso: ISO with offset, or naive (taken as Israel time); date-only gives midnight. */
    fun parseIso(v: String?, zone: ZoneId = TZ): ZonedDateTime? {
        val s = v?.trim()?.replace("Z", "+00:00") ?: return null
        if (s.isEmpty()) return null
        return try {
            OffsetDateTime.parse(s).atZoneSameInstant(zone)
        } catch (e: Exception) {
            try {
                java.time.LocalDateTime.parse(s).atZone(zone)
            } catch (e2: Exception) {
                try { LocalDate.parse(s).atStartOfDay(zone) } catch (e3: Exception) { null }
            }
        }
    }

    /** compiler.reference_time: for_date 07:00 local, against which everything time-relative is computed. */
    fun referenceTime(forDate: LocalDate, zone: ZoneId = TZ): ZonedDateTime = forDate.atTime(7, 0).atZone(zone)

    /** compiler.duration_he */
    fun durationHe(minutes: Int): String {
        val m0 = maxOf(0, minutes)
        val h = m0 / 60; val m = m0 % 60
        return when {
            h > 0 && m > 0 -> "$h שעות ו-$m דקות"
            h > 0 -> "$h שעות"
            else -> "$m דקות"
        }
    }

    /** urllib-style query value encoding (RFC 3986 unreserved kept). */
    fun q(s: String): String {
        val sb = StringBuilder()
        for (b in s.toByteArray(Charsets.UTF_8)) {
            val c = b.toInt() and 0xff
            if ((c in 'A'.code..'Z'.code) || (c in 'a'.code..'z'.code) || (c in '0'.code..'9'.code) || c == '-'.code || c == '.'.code || c == '_'.code || c == '~'.code) {
                sb.append(c.toChar())
            } else {
                sb.append('%').append("%02X".format(c))
            }
        }
        return sb.toString()
    }
}
