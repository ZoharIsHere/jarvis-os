package com.zohar.jarvis.update

import java.io.File
import java.io.InputStream
import java.security.MessageDigest

/** Pure (JVM-testable) integrity checks for downloaded APKs. */
object UpdateVerify {
    private val HEX64 = Regex("^[0-9a-f]{64}$")

    fun isSha256Hex(s: String?): Boolean = s != null && HEX64.matches(s.trim().lowercase())

    fun sha256Hex(input: InputStream): String {
        val md = MessageDigest.getInstance("SHA-256")
        val buf = ByteArray(64 * 1024)
        while (true) {
            val n = input.read(buf); if (n < 0) break
            md.update(buf, 0, n)
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    fun sha256Hex(file: File): String = file.inputStream().use { sha256Hex(it) }

    fun sha256Matches(file: File, expected: String): Boolean =
        isSha256Hex(expected) && MessageDigest.isEqual(
            sha256Hex(file).toByteArray(), expected.trim().lowercase().toByteArray(),
        )

    /** Signing certificates match iff both sides are non-empty and have identical sha256 digests. */
    fun certsMatch(installed: List<ByteArray>, candidate: List<ByteArray>): Boolean {
        if (installed.isEmpty() || candidate.isEmpty()) return false
        fun digests(l: List<ByteArray>) = l.map { MessageDigest.getInstance("SHA-256").digest(it).toList() }.toSet()
        return digests(installed) == digests(candidate)
    }
}
