package com.zohar.jarvis.link

import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.min
import kotlin.random.Random

/** Supabase Realtime (Phoenix) websocket with heartbeat and exponential-backoff reconnect. */
class RelayClient(
    private val scope: CoroutineScope,
    private val url: String,
    private val anon: String,
    private val channel: String,
    private val onEnvelope: (JSONObject) -> Unit,
    private val onState: (Boolean) -> Unit,
) {
    private val http = OkHttpClient.Builder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(0, TimeUnit.MILLISECONDS)
        .connectTimeout(15, TimeUnit.SECONDS)
        .build()
    private val refs = AtomicInteger(0)
    @Volatile private var ws: WebSocket? = null
    @Volatile private var joined = false
    private var runner: Job? = null
    private var heartbeat: Job? = null
    @Volatile private var closedSignal: kotlinx.coroutines.CompletableDeferred<Unit>? = null

    private fun ref() = refs.incrementAndGet().toString()

    fun start() {
        if (runner != null) return
        runner = scope.launch {
            var attempt = 0
            while (isActive) {
                val done = kotlinx.coroutines.CompletableDeferred<Unit>()
                closedSignal = done
                connectOnce(done)
                done.await()
                val wasJoined = joined
                joined = false
                onState(false)
                heartbeat?.cancel()
                val d = min(60_000L, 1_000L * (1L shl min(attempt, 6)))
                attempt = if (wasJoined) 0 else attempt + 1
                delay((d * (0.75 + Random.nextDouble() * 0.5)).toLong())
            }
        }
    }

    fun stop() {
        runner?.cancel(); runner = null
        heartbeat?.cancel()
        ws?.close(1000, "bye"); ws = null
        onState(false)
        http.dispatcher.executorService.shutdown()
    }

    fun send(event: String, envelope: JSONObject): Boolean {
        val s = ws ?: return false
        if (!joined) return false
        return s.send(Phoenix.broadcast(channel, event, envelope, ref()).toString())
    }

    private fun connectOnce(done: kotlinx.coroutines.CompletableDeferred<Unit>) {
        val joinRef = ref()
        val req = Request.Builder().url(Phoenix.wsUrl(url, anon)).build()
        ws = http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(Phoenix.join(channel, joinRef).toString())
                heartbeat?.cancel()
                heartbeat = scope.launch {
                    while (isActive) {
                        delay(Phoenix.HEARTBEAT_MS)
                        if (!webSocket.send(Phoenix.heartbeat(ref()).toString())) break
                    }
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (!joined && Phoenix.isJoinOk(text, channel, joinRef)) {
                    joined = true
                    onState(true)
                    return
                }
                val parsed = Phoenix.parseBroadcast(text, channel) ?: return
                if (parsed.first == Phoenix.EVENT_TO_PHONE) {
                    try { onEnvelope(parsed.second) } catch (e: Exception) { Log.w(TAG, "handler failed", e) }
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { done.complete(Unit) }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.i(TAG, "relay failure: ${t.javaClass.simpleName}")
                done.complete(Unit)
            }
        })
    }

    private companion object { const val TAG = "RelayClient" }
}
