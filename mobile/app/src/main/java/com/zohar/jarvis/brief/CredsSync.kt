package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import java.math.BigDecimal
import java.math.BigInteger

/*
 * creds.sync (docs/BRIEF.md section 5.2). The PC sends {v:1, hash, garmin?, gmail?, calendar?} over the E2E link;
 * hash = sha256 hex of json.dumps(payload_without_hash, sort_keys=True, separators=(",",":"), ensure_ascii=False)
 * as UTF-8 (core/briefing/creds.py). The phone recomputes it, stores the payload encrypted and answers
 * creds.ack {hash}. Nothing here ever logs or formats a value.
 */

/** The PC's Garmin DI access token and its expiry (unix seconds). [diToken] null = an old garth payload, unsupported. */
data class GarminCreds(val diToken: String?, val exp: Long?)
data class GmailCreds(val address: String, val appPassword: String)

data class Creds(val garmin: GarminCreds?, val gmail: GmailCreds?, val ics: List<String>) {
    companion object {
        val NONE = Creds(null, null, emptyList())

        fun parse(o: JSONObject?): Creds {
            o ?: return NONE
            val g = o.optJSONObject("garmin")?.let { g ->
                val tok = g.optString("di_token", "").trim()
                when {
                    tok.isNotEmpty() && tok != "null" ->
                        GarminCreds(tok, if (g.has("exp") && !g.isNull("exp")) g.optDouble("exp").toLong() else null)
                    g.has("oauth1") -> GarminCreds(null, null)
                    else -> null
                }
            }
            val m = o.optJSONObject("gmail")?.let { m ->
                val a = m.optString("address").trim()
                val p = m.optString("app_password").replace(Regex("\\s+"), "")
                if (a.isNotEmpty() && p.isNotEmpty()) GmailCreds(a, p) else null
            }
            val ics = o.optJSONObject("calendar")?.optJSONArray("ics")?.let { a ->
                (0 until a.length()).mapNotNull { i -> normIcsUrl(a.optString(i, "")) }
            }.orEmpty()
            return Creds(g, m, ics)
        }

        /** CalendarConnector.urls(): webcal:// becomes https://; only https is fetched on the phone. */
        fun normIcsUrl(raw: String): String? {
            var u = raw.trim()
            if (u.startsWith("webcal://")) u = "https://" + u.removePrefix("webcal://")
            return u.takeIf { it.startsWith("https://") }
        }
    }
}

object CredsSync {
    sealed interface Verdict {
        /** Hash matches: store [payloadJson] (if new) and ack [hash]. */
        data class Ok(val hash: String, val payloadJson: String) : Verdict
        data class Rejected(val reason: String) : Verdict
    }

    private val HEX64 = Regex("^[0-9a-f]{64}$")

    fun hash(payloadWithoutHash: JSONObject): String =
        RefreshUtil.sha256Hex(CanonicalJson.dumps(payloadWithoutHash).toByteArray(Charsets.UTF_8))

    fun verify(msg: JSONObject): Verdict {
        val claimed = msg.optString("hash", "")
        if (!HEX64.matches(claimed)) return Verdict.Rejected("missing or malformed hash")
        if (msg.optInt("v", -1) != 1) return Verdict.Rejected("unsupported version")
        val copy = JSONObject()
        for (k in msg.keys()) if (k != "hash") copy.put(k, msg.get(k))
        val actual = hash(copy)
        if (actual != claimed) return Verdict.Rejected("hash mismatch")
        return Verdict.Ok(claimed, msg.toString())
    }
}

/**
 * Python json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False), byte for byte:
 * keys sorted by code point, no spaces, non-ASCII written raw, only `"`, `\`, and control characters escaped
 * (\b \f \n \r \t short forms, others as lowercase \u00xx), `/` not escaped. Floats follow Python's repr.
 */
object CanonicalJson {
    fun dumps(v: Any?): String = StringBuilder().also { write(it, v) }.toString()

    private val CP_ORDER = Comparator<String> { a, b ->
        var i = 0; var j = 0
        while (i < a.length && j < b.length) {
            val ca = a.codePointAt(i); val cb = b.codePointAt(j)
            if (ca != cb) return@Comparator ca.compareTo(cb)
            i += Character.charCount(ca); j += Character.charCount(cb)
        }
        (a.length - i).compareTo(b.length - j)
    }

    private fun write(sb: StringBuilder, v: Any?) {
        when (v) {
            null, JSONObject.NULL -> sb.append("null")
            is JSONObject -> {
                sb.append('{')
                v.keys().asSequence().toList().sortedWith(CP_ORDER).forEachIndexed { i, k ->
                    if (i > 0) sb.append(',')
                    str(sb, k); sb.append(':'); write(sb, v.opt(k))
                }
                sb.append('}')
            }
            is JSONArray -> {
                sb.append('[')
                for (i in 0 until v.length()) { if (i > 0) sb.append(','); write(sb, v.opt(i)) }
                sb.append(']')
            }
            is Map<*, *> -> write(sb, JSONObject(v))
            is Collection<*> -> write(sb, JSONArray(v))
            is String -> str(sb, v)
            is Boolean -> sb.append(if (v) "true" else "false")
            is Int, is Long, is Short, is Byte, is BigInteger -> sb.append(v.toString())
            is BigDecimal -> sb.append(pyFloat(v.toDouble()))
            is Number -> sb.append(pyFloat(v.toDouble()))
            else -> str(sb, v.toString())
        }
    }

    private fun str(sb: StringBuilder, s: String) {
        sb.append('"')
        for (c in s) {
            when (c) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                '\b' -> sb.append("\\b")
                '\u000c' -> sb.append("\\f")
                else -> if (c.code < 0x20) sb.append("\\u%04x".format(c.code)) else sb.append(c)
            }
        }
        sb.append('"')
    }

    /** Python float repr: shortest round-trip digits; exponent form below 1e-4 or from 1e16 ("1e+16", "1e-05"). */
    fun pyFloat(d: Double): String {
        if (d.isNaN()) return "NaN"
        if (d.isInfinite()) return if (d > 0) "Infinity" else "-Infinity"
        if (d == 0.0) return if (1.0 / d < 0) "-0.0" else "0.0"
        val bd = BigDecimal(d.toString()).stripTrailingZeros()
        val digits = bd.unscaledValue().abs().toString()
        val exp = digits.length - 1 - bd.scale()          // decimal exponent of the first digit
        val sign = if (d < 0) "-" else ""
        return if (exp < -4 || exp >= 16) {
            val mant = if (digits.length == 1) digits else digits[0] + "." + digits.substring(1)
            sign + mant + "e" + (if (exp < 0) "-" else "+") + "%02d".format(kotlin.math.abs(exp))
        } else {
            val plain = bd.abs().toPlainString()
            sign + if (plain.contains('.')) plain else "$plain.0"
        }
    }
}
