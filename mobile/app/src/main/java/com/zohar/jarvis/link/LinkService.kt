package com.zohar.jarvis.link

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.speech.tts.TextToSpeech
import android.util.Log
import androidx.core.content.ContextCompat
import com.zohar.jarvis.alarm.AlarmRingService
import com.zohar.jarvis.alarm.AlarmScheduler
import com.zohar.jarvis.brief.BriefRepo
import com.zohar.jarvis.brief.CredsSync
import com.zohar.jarvis.status.StatusReporter
import com.zohar.jarvis.update.Updater
import com.zohar.jarvis.util.Notifier
import com.zohar.jarvis.util.Time
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

/** Holds the encrypted Supabase Realtime connection and executes commands from the PC. */
class LinkService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val main = Handler(Looper.getMainLooper())
    private var relay: RelayClient? = null
    private var envelope: Envelope? = null
    private var status: StatusReporter? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val n = Notifier.linkNotification(this, if (LinkHub.connected.value) "Linked to your PC" else "Connecting to your PC")
        if (Build.VERSION.SDK_INT >= 34) startForeground(Notifier.ID_LINK, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        else startForeground(Notifier.ID_LINK, n)
        if (relay == null) connect()
        return START_STICKY
    }

    private fun connect() {
        val p = Store.pairing(this)
        if (p == null) { stopSelf(); return }
        val env = Envelope(p.key, LazySodiumBox())
        envelope = env
        val client = RelayClient(
            scope, p.url, p.anon, Envelope.channelName(p.key),
            onEnvelope = { raw ->
                val msg = try { env.open(raw) } catch (e: EnvelopeException) { null }
                if (msg != null) handle(msg)
            },
            onState = { up ->
                LinkHub.setConnected(up)
                Notifier.updateLink(this, if (up) "Linked to your PC" else "Reconnecting")
                if (up) status?.report()
            },
        )
        relay = client
        LinkHub.sender = { type, data -> client.send(Phoenix.EVENT_TO_PC, env.seal(type, data)) }
        status = StatusReporter(this, scope) { LinkHub.send("status", it) }.also { it.start() }
        client.start()
        scope.launch { updateLoop() }
    }

    private suspend fun updateLoop() {
        while (scope.isActive) {
            if (System.currentTimeMillis() - Store.lastUpdateCheck(this) > 12 * 3600_000L) {
                Store.setLastUpdateCheck(this, System.currentTimeMillis())
                val info = Updater.check()
                if (info != null && info.versionCode > Store.notifiedVersion(this)) {
                    Store.setNotifiedVersion(this, info.versionCode)
                    Notifier.update(this, info.versionName)
                }
            }
            delay(30 * 60_000L)
        }
    }

    private fun handle(m: Msg) {
        val d = m.data
        when (m.type) {
            "alarm.set" -> {
                val at = try { Time.parseIso(d.getString("at_iso")) } catch (e: Exception) { return }
                val id = d.optString("id").ifBlank { "alarm-$at" }
                AlarmScheduler.set(this, StoredAlarm(id, at, d.optString("label"), d.optString("kind", "event")))
            }
            "alarm.cancel" -> AlarmScheduler.cancel(this, d.optString("id"))
            "wake.now" -> AlarmRingService.start(this, "wake-now-${System.currentTimeMillis() / 1000}", d.optString("reason", "Wake up, sir."))
            "focus.nudge" -> Notifier.focusNudge(this, d.optString("text", "Back to the task, sir."))
            "notify" -> Notifier.notify(this, d.optString("title", "JARVIS"), d.optString("text"))
            "call.request" -> Notifier.callRequest(
                this, d.optString("id").ifBlank { UUID.randomUUID().toString().take(8) },
                d.optString("number"), d.optString("name"), d.optString("reason"),
            )
            "brief.ready" -> scope.launch { BriefRepo.refresh(this@LinkService) }
            "creds.sync" -> scope.launch(Dispatchers.IO) { credsSync(d) }
            "say" -> {
                val text = d.optString("text")
                if (text.isNotBlank()) {
                    LinkHub.addChat(ChatLine(true, text))
                    if (getSystemService(PowerManager::class.java).isInteractive) main.post { speak(text) }
                }
            }
        }
    }

    /**
     * creds.sync (docs/BRIEF.md 5.2): verify the hash rule, store the payload encrypted when the hash is new, then
     * answer creds.ack {hash}. The PC resends until it sees the ack, so a known hash is acked again. Nothing about
     * the values is ever logged; a rejected message gets no ack (the PC keeps retrying and audits that).
     */
    private fun credsSync(d: JSONObject) {
        when (val v = CredsSync.verify(d)) {
            is CredsSync.Verdict.Ok -> {
                if (Store.credsHash(this) != v.hash) Store.saveCreds(this, v.hash, v.payloadJson)
                LinkHub.send("creds.ack", JSONObject().put("hash", v.hash))
            }
            is CredsSync.Verdict.Rejected -> Log.w(TAG, "creds.sync rejected: ${v.reason}")
        }
    }

    private fun speak(text: String) {
        val t = tts
        if (t == null) {
            tts = TextToSpeech(this) { st ->
                ttsReady = st == TextToSpeech.SUCCESS
                if (ttsReady) { tts?.language = Locale.getDefault(); tts?.speak(text, TextToSpeech.QUEUE_ADD, null, "say") }
            }
        } else if (ttsReady) {
            t.speak(text, TextToSpeech.QUEUE_ADD, null, "say")
        }
    }

    override fun onDestroy() {
        LinkHub.sender = null
        LinkHub.setConnected(false)
        status?.stop()
        relay?.stop()
        tts?.shutdown()
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "LinkService"

        fun start(ctx: Context) {
            if (Store.pairing(ctx) == null) return
            ContextCompat.startForegroundService(ctx, Intent(ctx, LinkService::class.java))
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, LinkService::class.java))
        }
    }
}
