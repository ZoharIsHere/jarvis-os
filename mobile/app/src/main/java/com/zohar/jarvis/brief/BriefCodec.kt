package com.zohar.jarvis.brief

import com.zohar.jarvis.link.Envelope
import com.zohar.jarvis.link.EnvelopeException
import com.zohar.jarvis.link.SecretBoxApi
import org.json.JSONObject
import java.security.MessageDigest
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.util.Base64

/** A decrypted drop: the parsed brief plus its raw data JSON (cached so the screen opens offline). */
data class Opened(val brief: Brief, val dataJson: String, val id: String?, val ts: Long?)

/**
 * Brief drop crypto (docs/BRIEF.md section 3, Phone). Same secretbox and envelope wire format as the link, but the
 * 120 s freshness / replay rules do NOT apply: a drop is read hours after it was written. Freshness is judged
 * from data.generated_at instead (see [isStale]).
 */
object BriefCodec {
    const val STALE_AFTER_HOURS = 48L

    /** hex(sha256("brief:" + pair_key bytes))[:40] */
    fun channel(pairKey: ByteArray): String {
        val md = MessageDigest.getInstance("SHA-256")
        md.update("brief:".toByteArray(Charsets.UTF_8))
        md.update(pairKey)
        return md.digest().joinToString("") { "%02x".format(it) }.substring(0, 40)
    }

    /** Body for POST {url}/rest/v1/rpc/brief_get. */
    fun getRequestBody(channel: String): String = JSONObject().put("p_channel", channel).toString()

    /**
     * Parses the brief_get response: {"env":{"n","c"},"updated_at"} or null (PostgREST returns `null` for a missing
     * drop). Returns the env object or null.
     */
    fun envFromResponse(body: String?): JSONObject? {
        val t = body?.trim().orEmpty()
        if (t.isEmpty() || t == "null") return null
        val o = try { JSONObject(t) } catch (e: Exception) { throw EnvelopeException("invalid drop response") }
        if (o.isNull("env")) return null
        return o.optJSONObject("env") ?: throw EnvelopeException("invalid drop response")
    }

    fun open(env: JSONObject, key: ByteArray, box: SecretBoxApi): Opened {
        if (key.size != Envelope.KEY_BYTES) throw EnvelopeException("bad key length")
        val obj = try {
            val dec = Base64.getDecoder()
            val nonce = dec.decode(env.getString("n"))
            val cipher = dec.decode(env.getString("c"))
            if (nonce.size != Envelope.NONCE_BYTES) throw EnvelopeException("bad nonce")
            val plain = box.open(cipher, nonce, key) ?: throw EnvelopeException("authentication failed")
            JSONObject(String(plain, Charsets.UTF_8))
        } catch (e: EnvelopeException) {
            throw e
        } catch (e: Exception) {
            throw EnvelopeException("invalid envelope: ${e.javaClass.simpleName}")
        }
        if (obj.optString("type") != "brief") throw EnvelopeException("not a brief")
        val data = obj.optJSONObject("data") ?: throw EnvelopeException("brief without data")
        val brief = try { BriefParser.parse(data) } catch (e: Exception) { throw EnvelopeException("unreadable brief") }
        val ts = if (obj.has("ts") && !obj.isNull("ts")) obj.optLong("ts") else null
        return Opened(brief, data.toString(), obj.optString("id").ifBlank { null }, ts)
    }

    /** Test helper and documentation of the PC side: seal a brief the way core/briefing does. */
    fun seal(data: JSONObject, key: ByteArray, box: SecretBoxApi, nonce: ByteArray, ts: Long, id: String): JSONObject {
        val plain = JSONObject().put("type", "brief").put("data", data).put("ts", ts).put("id", id).toString().toByteArray(Charsets.UTF_8)
        val b64 = Base64.getEncoder()
        return JSONObject().put("n", b64.encodeToString(nonce)).put("c", b64.encodeToString(box.seal(plain, nonce, key)))
    }

    /** True when generated_at is missing/unparseable or older than 48 h. */
    fun isStale(generatedAt: String?, now: Instant): Boolean {
        val g = generatedAt?.let { parseInstant(it) } ?: return true
        return Duration.between(g, now).toHours() >= STALE_AFTER_HOURS
    }

    fun parseInstant(iso: String): Instant? = try { OffsetDateTime.parse(iso).toInstant() } catch (e: Exception) {
        try { Instant.parse(iso) } catch (e2: Exception) { null }
    }
}
