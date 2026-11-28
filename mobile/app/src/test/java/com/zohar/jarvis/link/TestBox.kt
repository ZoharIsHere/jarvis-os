package com.zohar.jarvis.link

import org.bouncycastle.crypto.engines.XSalsa20Engine
import org.bouncycastle.crypto.macs.Poly1305
import org.bouncycastle.crypto.params.KeyParameter
import org.bouncycastle.crypto.params.ParametersWithIV

/** Pure-JVM crypto_secretbox_easy (XSalsa20-Poly1305) built from BouncyCastle for unit tests. */
class TestBox : SecretBoxApi {
    private fun stream(key: ByteArray, nonce: ByteArray): XSalsa20Engine =
        XSalsa20Engine().also { it.init(true, ParametersWithIV(KeyParameter(key), nonce)) }

    private fun mac(polyKey: ByteArray, data: ByteArray): ByteArray {
        val p = Poly1305()
        p.init(KeyParameter(polyKey))
        p.update(data, 0, data.size)
        val out = ByteArray(16)
        p.doFinal(out, 0)
        return out
    }

    override fun seal(message: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray {
        val e = stream(key, nonce)
        val polyKey = ByteArray(32); e.processBytes(ByteArray(32), 0, 32, polyKey, 0)
        val ct = ByteArray(message.size); e.processBytes(message, 0, message.size, ct, 0)
        return mac(polyKey, ct) + ct
    }

    override fun open(cipher: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray? {
        if (cipher.size < 16) return null
        val e = stream(key, nonce)
        val polyKey = ByteArray(32); e.processBytes(ByteArray(32), 0, 32, polyKey, 0)
        val tag = cipher.copyOfRange(0, 16)
        val ct = cipher.copyOfRange(16, cipher.size)
        if (!java.security.MessageDigest.isEqual(tag, mac(polyKey, ct))) return null
        val out = ByteArray(ct.size); e.processBytes(ct, 0, ct.size, out, 0)
        return out
    }
}
