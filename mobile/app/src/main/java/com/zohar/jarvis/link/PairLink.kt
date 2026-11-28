package com.zohar.jarvis.link

import java.net.URI
import java.net.URLDecoder
import java.security.MessageDigest

/** Pure (JVM-testable) parsing and policy for jarvis://pair links. */
object PairLink {
    /** Only Supabase project hosts may carry the link: https://<ref>.supabase.co */
    fun isSupabaseUrl(url: String): Boolean = try {
        val u = URI(url.trim())
        val host = u.host?.lowercase().orEmpty()
        u.scheme == "https" && u.userInfo == null && (u.port == -1 || u.port == 443) &&
            host.length > ".supabase.co".length && host.endsWith(".supabase.co") &&
            host.removeSuffix(".supabase.co").all { it.isLetterOrDigit() || it == '-' || it == '.' }
    } catch (e: Exception) {
        false
    }

    /** First 8 hex chars of sha256(raw 32-byte key). The PC HUD pair screen shows the same value. */
    fun fingerprint(key: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(key).joinToString("") { "%02x".format(it) }.substring(0, 8)

    private fun query(u: URI): Map<String, String> {
        val out = HashMap<String, String>()
        for (part in (u.rawQuery ?: return out).split('&')) {
            val i = part.indexOf('=')
            if (i <= 0) continue
            out.putIfAbsent(
                URLDecoder.decode(part.substring(0, i), "UTF-8"),
                URLDecoder.decode(part.substring(i + 1), "UTF-8"),
            )
        }
        return out
    }

    /** Returns null if malformed or if the backend URL is not https://(project).supabase.co. */
    fun parse(raw: String): Pairing? = try {
        val u = URI(raw.trim())
        if (u.scheme != "jarvis" || u.host != "pair") {
            null
        } else {
            val q = query(u)
            val key = Envelope.keyFromB64Url(q["k"] ?: return null)
            val url = q["u"] ?: return null
            val anon = q["a"] ?: return null
            if (!isSupabaseUrl(url) || anon.isBlank()) null else Pairing(key, url.trim(), anon)
        }
    } catch (e: Exception) {
        null
    }

    /** A deep link may only pre-fill the pair screen, and never while a pairing exists. */
    fun deepLinkAllowed(alreadyPaired: Boolean): Boolean = !alreadyPaired
}
