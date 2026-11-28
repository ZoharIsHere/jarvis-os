package com.zohar.jarvis.call

/** Pure (JVM-testable) guards for the call confirmation screen. */
object CallPolicy {
    private val NUMBER = Regex("^\\+?[0-9]{3,15}$")

    fun isValidNumber(number: String): Boolean = NUMBER.matches(number)
}

/** The confirm screen belongs to the first request it showed; later intents cannot swap the number under the user. */
class FirstRequestLock {
    var id: String? = null
        private set

    /** True only for the request that was accepted first (or the first call itself). */
    @Synchronized
    fun accept(requestId: String): Boolean {
        val cur = id
        if (cur == null) { id = requestId; return true }
        return cur == requestId
    }
}
