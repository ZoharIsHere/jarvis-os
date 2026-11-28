package com.zohar.jarvis.link

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.util.Base64

class EnvelopeTest {
    private val key = ByteArray(32) { it.toByte() }
    private var now = 1000L
    private fun env(k: ByteArray = key) = Envelope(k, TestBox(), clock = { now })

    private fun expectFail(substr: String, block: () -> Unit) {
        try {
            block(); fail("expected EnvelopeException")
        } catch (e: EnvelopeException) {
            assertTrue(e.message, e.message!!.contains(substr))
        }
    }

    @Test fun roundtrip() {
        val sealed = env().seal("user.say", JSONObject().put("text", "שלום"))
        val m = env().open(sealed)
        assertEquals("user.say", m.type)
        assertEquals("שלום", m.data.getString("text"))
    }

    @Test fun interopWithPyNaCl() {
        // Produced by PyNaCl: key=bytes(range(32)), nonce=bytes(range(100,124)).
        val nonceB64 = "ZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXp7"
        val cipherB64 = "vZ8UJUxEx2Diqafc2EgyMnmb7bBK0+zTko5C7RWogXxf3lmF3t1pb8N0NrYwqaHtxAObODxe6caIOjUWczHnVPGgnjQw7119OcMyZriDrFdh9g=="
        val m = env().open(JSONObject().put("n", nonceB64).put("c", cipherB64))
        assertEquals("say", m.type); assertEquals("hello sir", m.data.getString("text")); assertEquals("abc123", m.id)
        val plain = """{"type":"say","data":{"text":"hello sir"},"ts":1000,"id":"abc123"}""".toByteArray()
        val nonce = Base64.getDecoder().decode(nonceB64)
        assertEquals(cipherB64, Base64.getEncoder().encodeToString(TestBox().seal(plain, nonce, key)))
    }

    @Test fun tamperRejected() {
        val sealed = env().seal("say")
        val raw = Base64.getDecoder().decode(sealed.getString("c")); raw[raw.size - 1] = (raw.last().toInt() xor 1).toByte()
        sealed.put("c", Base64.getEncoder().encodeToString(raw))
        expectFail("authentication") { env().open(sealed) }
    }

    @Test fun wrongKeyRejected() {
        val sealed = env().seal("say")
        expectFail("authentication") { env(ByteArray(32) { 9 }).open(sealed) }
    }

    @Test fun replayRejected() {
        val receiver = env()
        val sealed = env().seal("say")
        receiver.open(sealed)
        expectFail("replayed") { receiver.open(sealed) }
    }

    @Test fun staleAndFutureRejected() {
        val sealed = env().seal("say")
        now += 121
        expectFail("stale") { env().open(sealed) }
        now = 1000
        expectFail("stale") { env().open(env().seal("say", ts = 1500)) }
    }

    @Test fun garbageRejected() {
        expectFail("invalid") { env().open(JSONObject()) }
        expectFail("bad nonce") { env().open(JSONObject().put("n", "AAAA").put("c", "AAAA")) }
    }

    @Test fun keyAndChannel() {
        val s = Envelope.keyToB64Url(key)
        assertArrayEquals(key, Envelope.keyFromB64Url(s))
        assertEquals(32, Envelope.channelName(key).length)
        // sha256(bytes(range(32))) first 32 hex chars
        assertEquals("630dcd2966c4336691125448bbb25b4f", Envelope.channelName(key))
    }

    @Test fun phoenixFraming() {
        assertEquals("wss://x.supabase.co/realtime/v1/websocket?apikey=K&vsn=1.0.0", Phoenix.wsUrl("https://x.supabase.co/", "K"))
        val j = Phoenix.join("ch", "1")
        assertEquals("realtime:ch", j.getString("topic")); assertEquals("phx_join", j.getString("event"))
        val b = Phoenix.broadcast("ch", Phoenix.EVENT_TO_PC, JSONObject().put("n", "a").put("c", "b"), "2")
        val parsed = Phoenix.parseBroadcast(b.toString(), "ch")!!
        assertEquals(Phoenix.EVENT_TO_PC, parsed.first); assertEquals("a", parsed.second.getString("n"))
        assertEquals(null, Phoenix.parseBroadcast(b.toString(), "other"))
        assertEquals(null, Phoenix.parseBroadcast("nope", "ch"))
        assertTrue(Phoenix.isJoinOk("""{"topic":"realtime:ch","event":"phx_reply","ref":"1","payload":{"status":"ok"}}""", "ch", "1"))
    }
}
