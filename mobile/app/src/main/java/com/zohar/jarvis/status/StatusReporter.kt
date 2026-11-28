package com.zohar.jarvis.status

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import android.os.Process
import androidx.core.content.ContextCompat
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.util.Time
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Reports battery / screen / last unlock / foreground app. Polls every 60 s, and only while the screen is on. */
class StatusReporter(private val ctx: Context, private val scope: CoroutineScope, private val send: (JSONObject) -> Unit) {
    private var job: Job? = null

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            when (i.action) {
                Intent.ACTION_USER_PRESENT -> { Store.setLastUnlockMs(ctx, System.currentTimeMillis()); report() }
                Intent.ACTION_SCREEN_ON -> report()
                Intent.ACTION_SCREEN_OFF -> report(screenOnOverride = false)
            }
        }
    }

    fun start() {
        val f = IntentFilter().apply {
            addAction(Intent.ACTION_USER_PRESENT); addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_SCREEN_OFF)
        }
        ContextCompat.registerReceiver(ctx, receiver, f, ContextCompat.RECEIVER_NOT_EXPORTED)
        job = scope.launch {
            while (isActive) {
                if (isScreenOn()) report()
                delay(INTERVAL_MS)
            }
        }
    }

    fun stop() {
        job?.cancel()
        try { ctx.unregisterReceiver(receiver) } catch (_: Exception) {}
    }

    fun report(screenOnOverride: Boolean? = null) {
        scope.launch {
            try { send(snapshot(screenOnOverride)) } catch (_: Exception) {}
        }
    }

    private fun isScreenOn() = ctx.getSystemService(PowerManager::class.java).isInteractive

    private fun snapshot(screenOnOverride: Boolean?): JSONObject {
        val screen = screenOnOverride ?: isScreenOn()
        val bm = ctx.getSystemService(BatteryManager::class.java)
        val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val plug = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        val o = JSONObject().put("battery", level).put("charging", plug != 0).put("screen_on", screen)
        val unlock = Store.lastUnlockMs(ctx)
        if (unlock > 0) o.put("last_unlock_iso", Time.iso(unlock))
        if (screen) foregroundApp(ctx)?.let { o.put("foreground_app", it) }
        return o
    }

    companion object {
        const val INTERVAL_MS = 60_000L

        fun hasUsageAccess(ctx: Context): Boolean {
            val ops = ctx.getSystemService(AppOpsManager::class.java)
            val mode = if (Build.VERSION.SDK_INT >= 29)
                ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), ctx.packageName)
            else @Suppress("DEPRECATION") ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), ctx.packageName)
            return mode == AppOpsManager.MODE_ALLOWED
        }

        fun foregroundApp(ctx: Context): String? {
            if (!hasUsageAccess(ctx)) return null
            val usm = ctx.getSystemService(UsageStatsManager::class.java)
            val end = System.currentTimeMillis()
            val events = usm.queryEvents(end - 3 * 3600_000L, end)
            val e = UsageEvents.Event()
            val resumed = if (Build.VERSION.SDK_INT >= 29) UsageEvents.Event.ACTIVITY_RESUMED else @Suppress("DEPRECATION") UsageEvents.Event.MOVE_TO_FOREGROUND
            val paused = if (Build.VERSION.SDK_INT >= 29) UsageEvents.Event.ACTIVITY_PAUSED else @Suppress("DEPRECATION") UsageEvents.Event.MOVE_TO_BACKGROUND
            var last: String? = null
            while (events.hasNextEvent()) {
                events.getNextEvent(e)
                if (e.eventType == resumed) last = e.packageName
                else if (e.eventType == paused && e.packageName == last) last = null
            }
            return last
        }
    }
}
