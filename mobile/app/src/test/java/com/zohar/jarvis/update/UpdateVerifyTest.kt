package com.zohar.jarvis.update

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.security.MessageDigest

class UpdateVerifyTest {
    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    @Test fun shaMatchAndMismatch() {
        val f = File.createTempFile("apk", ".apk").apply { writeBytes("payload".toByteArray()); deleteOnExit() }
        assertTrue(UpdateVerify.sha256Matches(f, sha("payload".toByteArray())))
        assertTrue(UpdateVerify.sha256Matches(f, sha("payload".toByteArray()).uppercase()))
        assertFalse(UpdateVerify.sha256Matches(f, sha("other".toByteArray())))
        assertFalse(UpdateVerify.sha256Matches(f, ""))
        assertFalse(UpdateVerify.sha256Matches(f, "abc"))
    }

    @Test fun certsMustMatchExactlyAndNonEmpty() {
        val a = "certA".toByteArray(); val b = "certB".toByteArray()
        assertTrue(UpdateVerify.certsMatch(listOf(a), listOf(a.copyOf())))
        assertFalse(UpdateVerify.certsMatch(listOf(a), listOf(b)))
        assertFalse(UpdateVerify.certsMatch(listOf(a), listOf(a, b)))
        assertFalse(UpdateVerify.certsMatch(emptyList(), emptyList()))
        assertFalse(UpdateVerify.certsMatch(listOf(a), emptyList()))
    }

    @Test fun manifestWithoutHashIsRefused() {
        val url = "https://github.com/ZoharIsHere/jarvis-os-releases/releases/download/v9/app.apk"
        val good = """{"android":{"version_code":999,"version_name":"9.0.0","url":"$url","sha256":"${"a".repeat(64)}"}}"""
        val noHash = """{"android":{"version_code":999,"version_name":"9.0.0","url":"$url"}}"""
        val badHash = """{"android":{"version_code":999,"version_name":"9.0.0","url":"$url","sha256":"xyz"}}"""
        assertEquals("a".repeat(64), Updater.parse(good, currentCode = 1)?.sha256)
        assertNull(Updater.parse(noHash, currentCode = 1))
        assertNull(Updater.parse(badHash, currentCode = 1))
    }
}
