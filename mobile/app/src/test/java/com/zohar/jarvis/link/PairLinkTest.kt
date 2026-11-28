package com.zohar.jarvis.link

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.URLEncoder
import java.security.MessageDigest

class PairLinkTest {
    private val key = ByteArray(32) { it.toByte() }
    private fun uri(url: String, k: ByteArray = key, anon: String = "anonkey") =
        "jarvis://pair?k=${Envelope.keyToB64Url(k)}&u=${URLEncoder.encode(url, "UTF-8")}&a=${URLEncoder.encode(anon, "UTF-8")}"

    @Test fun acceptsSupabaseHostOnly() {
        assertNotNull(PairLink.parse(uri("https://abcdefgh.supabase.co")))
        assertNull(PairLink.parse(uri("https://evil.example")))
        assertNull(PairLink.parse(uri("https://supabase.co.evil.example")))
        assertNull(PairLink.parse(uri("https://evil.example/.supabase.co")))
        assertNull(PairLink.parse(uri("http://abcdefgh.supabase.co")))
        assertNull(PairLink.parse(uri("https://user:pw@abcdefgh.supabase.co")))
        assertNull(PairLink.parse(uri("https://supabase.co")))
        assertFalse(PairLink.isSupabaseUrl("https://abc.supabase.co.evil.com"))
    }

    @Test fun rejectsMalformed() {
        assertNull(PairLink.parse("jarvis://other?k=x"))
        assertNull(PairLink.parse("https://pair?k=x"))
        assertNull(PairLink.parse(uri("https://abc.supabase.co", anon = " ")))
        assertNull(PairLink.parse("jarvis://pair?k=short&u=https%3A%2F%2Fabc.supabase.co&a=x"))
    }

    @Test fun fingerprintIsFirst8HexOfSha256() {
        val expected = MessageDigest.getInstance("SHA-256").digest(key).joinToString("") { "%02x".format(it) }.take(8)
        assertEquals(expected, PairLink.fingerprint(key))
        assertEquals(8, PairLink.fingerprint(key).length)
        // value shared with tests/security/test_pairing_fingerprint.py (PC side)
        assertEquals("630dcd29", PairLink.fingerprint(key))
    }

    @Test fun deepLinkNeverReplacesExistingPairing() {
        assertFalse(PairLink.deepLinkAllowed(alreadyPaired = true))
        assertTrue(PairLink.deepLinkAllowed(alreadyPaired = false))
    }
}
