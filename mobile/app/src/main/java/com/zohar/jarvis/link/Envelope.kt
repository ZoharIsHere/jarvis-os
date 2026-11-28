package com.zohar.jarvis.link

import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/** XSalsa20-Poly1305 secretbox primitive (crypto_secretbox_easy). Injected so JVM tests can run without natives. */
interface SecretBoxApi {
    /** Returns mac(16) || ciphertext. */
    fun seal(message: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray

    /** Returns plaintext or null on authentication failure. */
    fun open(cipher: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray?
}

class EnvelopeException(message: String) : Exception(message)

data class Msg(val type: String, val data: JSONObject, val ts: Long, val id: String)

/** Remembers message ids slightly longer than the freshness window. */
class ReplayCache(private val ttlS: Long = Envelope.MAX_SKEW_S * 2, private val maxItems: Int = 4096) {
    private val seen = LinkedHashMap<String, Long>()

    @Synchronized
    fun checkAndAdd(id: String, now: Long): Boolean {
        val it = seen.entries.iterator()
        while (it.hasNext()) {
            if (now - it.next().value > ttlS) it.remove() else break
        }
        if (seen.containsKey(id)) return false
        seen[id] = now
        while (seen.size > maxItems) {
            val first = seen.entries.iterator()
            first.next(); first.remove()
        }
        return true
    }
}

/**
 * Wire format (CONTRACT section 7): {"n": b64(nonce 24B), "c": b64(secretbox)}; plaintext JSON
 * {"type","data","ts","id"} with ts in unix epoch SECONDS. Standard padded base64 for n and c.
 */
class Envelope(
    private val key: ByteArray,
    private val box: SecretBoxApi,
    private val clock: () -> Long = { System.currentTimeMillis() / 1000 },
    private val random: (Int) -> ByteArray = { n -> ByteArray(n).also { SecureRandom().nextBytes(it) } },
) {
    private val replay = ReplayCache()

    init {
        require(key.size == KEY_BYTES) { "pair key must be 32 bytes" }
    }

    fun seal(type: String, data: JSONObject = JSONObject(), id: String? = null, ts: Long? = null): JSONObject {
        val mid = id ?: java.util.UUID.randomUUID().toString().replace("-", "")
        val plain = JSONObject()
            .put("type", type).put("data", data).put("ts", ts ?: clock()).put("id", mid)
            .toString().toByteArray(Charsets.UTF_8)
        val nonce = random(NONCE_BYTES)
        val cipher = box.seal(plain, nonce, key)
        replay.checkAndAdd(mid, clock())
        val b64 = Base64.getEncoder()
        return JSONObject().put("n", b64.encodeToString(nonce)).put("c", b64.encodeToString(cipher))
    }

    fun open(env: JSONObject): Msg {
        val msg: Msg = try {
            val dec = Base64.getDecoder()
            val nonce = dec.decode(env.getString("n"))
            val cipher = dec.decode(env.getString("c"))
            if (nonce.size != NONCE_BYTES) throw EnvelopeException("bad nonce")
            val plain = box.open(cipher, nonce, key) ?: throw EnvelopeException("authentication failed")
            val obj = JSONObject(String(plain, Charsets.UTF_8))
            Msg(obj.getString("type"), obj.optJSONObject("data") ?: JSONObject(), obj.getLong("ts"), obj.getString("id"))
        } catch (e: EnvelopeException) {
            throw e
        } catch (e: Exception) {
            throw EnvelopeException("invalid envelope: ${e.javaClass.simpleName}")
        }
        val now = clock()
        if (kotlin.math.abs(now - msg.ts) > MAX_SKEW_S) throw EnvelopeException("stale message")
        if (!replay.checkAndAdd(msg.id, now)) throw EnvelopeException("replayed message")
        return msg
    }

    companion object {
        const val MAX_SKEW_S = 120L
        const val KEY_BYTES = 32
        const val NONCE_BYTES = 24

        fun keyFromB64Url(s: String): ByteArray {
            val k = Base64.getUrlDecoder().decode(s.trim().trimEnd('='))
            if (k.size != KEY_BYTES) throw EnvelopeException("bad key length")
            return k
        }

        fun keyToB64Url(k: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(k)

        /** hex(sha256(pair_key))[:32] */
        fun channelName(key: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(key).joinToString("") { "%02x".format(it) }.substring(0, 32)
    }
}
