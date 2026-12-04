package com.zohar.jarvis.brief

import com.zohar.jarvis.link.EnvelopeException
import com.zohar.jarvis.link.TestBox
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.time.Instant

class BriefCodecTest {
    private val key = ByteArray(32) { it.toByte() }

    private fun expectFail(substr: String, block: () -> Unit) {
        try {
            block(); fail("expected EnvelopeException")
        } catch (e: EnvelopeException) {
            assertTrue(e.message, e.message!!.contains(substr))
        }
    }

    @Test fun channelDerivation() {
        // python: hashlib.sha256(b"brief:" + bytes(range(32))).hexdigest()[:40]
        assertEquals("50d68152813edfb3bccf48d34632aae137a7900d", BriefCodec.channel(key))
        assertEquals("ba458b7654916c8bb6a8ada954dfb0349e5a24ac", BriefCodec.channel(ByteArray(32) { 0xAB.toByte() }))
        assertEquals(40, BriefCodec.channel(key).length)
    }

    @Test fun requestBody() {
        assertEquals("abc", JSONObject(BriefCodec.getRequestBody("abc")).getString("p_channel"))
    }

    @Test fun roundTripIgnoresTsWindow() {
        val data = JSONObject().put("v", 1).put("issue", 9).put("name", "זהר").put("generated_at", "2026-12-04T01:30:12+02:00")
        // ts is a day old: the link's 120 s rule must not apply to drops
        val env = BriefCodec.seal(data, key, TestBox(), ByteArray(24) { 7 }, ts = 1L, id = "x")
        val opened = BriefCodec.open(env, key, TestBox())
        assertEquals(9, opened.brief.issue); assertEquals("זהר", opened.brief.name); assertEquals("x", opened.id)
        assertEquals(9, BriefParser.parse(opened.dataJson).issue) // cached form parses back
        // opening the same drop twice is fine (no replay cache for drops)
        assertEquals(9, BriefCodec.open(env, key, TestBox()).brief.issue)
    }

    @Test fun interopWithPyNaCl() {
        // Sealed by PyNaCl as core/briefing does: key=bytes(range(32)), nonce=bytes(range(50,74)).
        val env = JSONObject()
            .put("n", "MjM0NTY3ODk6Ozw9Pj9AQUJDREVGR0hJ")
            .put(
                "c",
                "ztXApNLhHu0+GFkFnyiwOVUmJYeJrtBcQDVzw8X+4FoGYixM7sBAQLnv/s7aIs1KXRt1ETSNGkbya/CdYixHgg62+WT94Z7sO0zvqd40KOqIu80CO1BSg1mBJdKoT0iQz1EbrdNkwODUZrB7zgPBpqmL82ANokKyDXTf3kGUo0MuqkDiUMxlIzQGuaHV4pf5to1pWu4cWBhpbNZHaO552nODomEIfz2ylw4VghqrDUqtcNlb+9btdRK0koP0UL3cCOSX6lq7MuA5u2YQS6Pp801ChbHawNKKxrvJOYaluONiaMR9TiS0AYy+NiWk9EE1ip2NbrdOamr+5IG74uAHUxq7",
            )
        val o = BriefCodec.open(env, key, TestBox())
        assertEquals(112, o.brief.issue); assertEquals("זהר", o.brief.name); assertEquals("ריצה", o.brief.checklist.single().label)
        assertEquals("drop-1", o.id); assertEquals(1764804612L, o.ts)
    }

    @Test fun wrongKeyTamperAndType() {
        val env = BriefCodec.seal(JSONObject().put("v", 1), key, TestBox(), ByteArray(24), 1L, "a")
        expectFail("authentication") { BriefCodec.open(env, ByteArray(32) { 1 }, TestBox()) }
        expectFail("invalid") { BriefCodec.open(JSONObject(), key, TestBox()) }
        val notBrief = JSONObject().put("type", "say").put("data", JSONObject()).put("ts", 1).put("id", "z").toString().toByteArray()
        val b64 = java.util.Base64.getEncoder()
        val sealed = JSONObject().put("n", b64.encodeToString(ByteArray(24))).put("c", b64.encodeToString(TestBox().seal(notBrief, ByteArray(24), key)))
        expectFail("not a brief") { BriefCodec.open(sealed, key, TestBox()) }
    }

    @Test fun dropResponse() {
        assertNull(BriefCodec.envFromResponse(null))
        assertNull(BriefCodec.envFromResponse("null"))
        assertNull(BriefCodec.envFromResponse(""))
        assertNull(BriefCodec.envFromResponse("""{"env":null,"updated_at":null}"""))
        assertEquals("N", BriefCodec.envFromResponse("""{"env":{"n":"N","c":"C"},"updated_at":"2026-12-04T01:31:00Z"}""")!!.getString("n"))
        expectFail("invalid drop") { BriefCodec.envFromResponse("<html>") }
    }

    @Test fun staleAfter48h() {
        val gen = "2026-12-04T01:30:00+02:00"
        assertFalse(BriefCodec.isStale(gen, Instant.parse("2026-12-05T23:00:00Z")))
        assertTrue(BriefCodec.isStale(gen, Instant.parse("2026-12-05T23:30:00Z")))
        assertTrue(BriefCodec.isStale(null, Instant.parse("2026-12-04T00:00:00Z")))
        assertTrue(BriefCodec.isStale("garbage", Instant.parse("2026-12-04T00:00:00Z")))
    }
}
