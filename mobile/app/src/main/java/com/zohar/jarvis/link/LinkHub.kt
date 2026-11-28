package com.zohar.jarvis.link

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONObject
import java.util.concurrent.ConcurrentLinkedQueue

data class ChatLine(val fromJarvis: Boolean, val text: String, val at: Long = System.currentTimeMillis())

/** Process-wide rendezvous between UI, alarm components and the LinkService connection. */
object LinkHub {
    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected.asStateFlow()

    private val _chat = MutableStateFlow<List<ChatLine>>(emptyList())
    val chat: StateFlow<List<ChatLine>> = _chat.asStateFlow()

    @Volatile var sender: ((String, JSONObject) -> Boolean)? = null
    private val outbox = ConcurrentLinkedQueue<Pair<String, JSONObject>>()

    fun setConnected(v: Boolean) { _connected.value = v; if (v) flush() }

    fun addChat(line: ChatLine) { _chat.value = (_chat.value + line).takeLast(60) }

    /** Sends now if connected, otherwise queues (max 50) until the relay is joined. */
    fun send(type: String, data: JSONObject) {
        val s = sender
        if (s != null && _connected.value && s(type, data)) return
        outbox.add(type to data)
        while (outbox.size > 50) outbox.poll()
    }

    private fun flush() {
        val s = sender ?: return
        while (true) {
            val m = outbox.peek() ?: return
            if (!s(m.first, m.second)) return
            outbox.poll()
        }
    }
}
