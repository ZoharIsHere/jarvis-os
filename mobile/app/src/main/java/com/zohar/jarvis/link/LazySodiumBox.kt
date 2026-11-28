package com.zohar.jarvis.link

import com.goterl.lazysodium.LazySodiumAndroid
import com.goterl.lazysodium.SodiumAndroid

/** Production secretbox via lazysodium-android (libsodium). */
class LazySodiumBox : SecretBoxApi {
    private val sodium = LazySodiumAndroid(SodiumAndroid())

    override fun seal(message: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray {
        val out = ByteArray(message.size + MAC_BYTES)
        check(sodium.cryptoSecretBoxEasy(out, message, message.size.toLong(), nonce, key)) { "secretbox failed" }
        return out
    }

    override fun open(cipher: ByteArray, nonce: ByteArray, key: ByteArray): ByteArray? {
        if (cipher.size < MAC_BYTES) return null
        val out = ByteArray(cipher.size - MAC_BYTES)
        return if (sodium.cryptoSecretBoxOpenEasy(out, cipher, cipher.size.toLong(), nonce, key)) out else null
    }

    private companion object {
        const val MAC_BYTES = 16
    }
}
