package com.zohar.jarvis.util

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.zohar.jarvis.MainActivity
import com.zohar.jarvis.R
import com.zohar.jarvis.call.CallConfirmActivity

object Notifier {
    const val CH_LINK = "link"
    const val CH_ALARM = "alarm"
    const val CH_NOTIFY = "notify"
    const val CH_FOCUS = "focus"
    const val CH_CALL = "call"
    const val CH_UPDATE = "update"
    const val CH_BRIEF = "brief"

    const val ID_LINK = 1001
    const val ID_ALARM = 1002
    const val ID_CALL = 1003
    const val ID_UPDATE = 1004
    const val ID_BRIEF = 1005

    /** MainActivity extra: open straight into the morning brief. */
    const val EXTRA_OPEN = "open"
    const val OPEN_BRIEF = "brief"

    fun createChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        fun ch(id: String, name: String, imp: Int, desc: String, block: NotificationChannel.() -> Unit = {}) {
            val c = NotificationChannel(id, name, imp).apply { description = desc; lightColor = Color.CYAN; block() }
            nm.createNotificationChannel(c)
        }
        ch(CH_LINK, "Link status", NotificationManager.IMPORTANCE_MIN, "Keeps the connection to your PC alive") { setShowBadge(false) }
        ch(CH_ALARM, "Alarms", NotificationManager.IMPORTANCE_HIGH, "Wake-up alarms") { setSound(null, null); enableVibration(false) }
        ch(CH_NOTIFY, "Messages from JARVIS", NotificationManager.IMPORTANCE_DEFAULT, "Notices and reminders")
        ch(CH_FOCUS, "Focus nudges", NotificationManager.IMPORTANCE_HIGH, "Alerts when you drift during a focus block") {
            enableVibration(true); vibrationPattern = longArrayOf(0, 200, 100, 200)
        }
        ch(CH_CALL, "Call requests", NotificationManager.IMPORTANCE_HIGH, "JARVIS asks to place a call")
        ch(CH_UPDATE, "Updates", NotificationManager.IMPORTANCE_DEFAULT, "New JARVIS versions")
        ch(CH_BRIEF, "Morning brief", NotificationManager.IMPORTANCE_DEFAULT, "The daily brief, ready at 06:30")
    }

    private fun canPost(ctx: Context): Boolean =
        Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun openApp(ctx: Context): PendingIntent = PendingIntent.getActivity(
        ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    fun linkNotification(ctx: Context, text: String) = NotificationCompat.Builder(ctx, CH_LINK)
        .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle("JARVIS").setContentText(text)
        .setContentIntent(openApp(ctx)).setOngoing(true).setPriority(NotificationCompat.PRIORITY_MIN)
        .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE).build()

    fun updateLink(ctx: Context, text: String) {
        if (canPost(ctx)) NotificationManagerCompat.from(ctx).notify(ID_LINK, linkNotification(ctx, text))
    }

    fun post(ctx: Context, id: Int, channel: String, title: String, text: String, high: Boolean = false) {
        if (!canPost(ctx)) return
        val n = NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(openApp(ctx)).setAutoCancel(true)
            .setPriority(if (high) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(if (high) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_MESSAGE)
            .build()
        NotificationManagerCompat.from(ctx).notify(id, n)
    }

    fun notify(ctx: Context, title: String, text: String) = post(ctx, (System.nanoTime() and 0x7fffff).toInt() + 5000, CH_NOTIFY, title, text)

    fun focusNudge(ctx: Context, text: String) {
        post(ctx, 1010, CH_FOCUS, "Focus, sir", text, high = true)
        Overlay.show(ctx, text)
    }

    /** 06:30 "התדריך מוכן"; opens the brief. Lock screen shows only the title (the brief holds private data). */
    fun brief(ctx: Context, issue: Int?) {
        if (!canPost(ctx)) return
        val intent = Intent(ctx, MainActivity::class.java).putExtra(EXTRA_OPEN, OPEN_BRIEF)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pi = PendingIntent.getActivity(ctx, ID_BRIEF, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val title = "התדריך מוכן"
        val text = issue?.let { "גיליון $it מחכה לך." } ?: "הגיליון של הבוקר מחכה לך."
        val pub = NotificationCompat.Builder(ctx, CH_BRIEF).setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle(title).build()
        val n = NotificationCompat.Builder(ctx, CH_BRIEF)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle(title).setContentText(text)
            .setContentIntent(pi).setAutoCancel(true)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setPublicVersion(pub)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .build()
        NotificationManagerCompat.from(ctx).notify(ID_BRIEF, n)
    }

    fun update(ctx: Context, versionName: String) = post(ctx, ID_UPDATE, CH_UPDATE, "Update available", "JARVIS $versionName is ready. Open the app to install.")

    /** Full-screen call confirmation (wakes the screen when locked). */
    fun callRequest(ctx: Context, id: String, number: String, name: String, reason: String) {
        val intent = Intent(ctx, CallConfirmActivity::class.java)
            .putExtra(CallConfirmActivity.EXTRA_ID, id).putExtra(CallConfirmActivity.EXTRA_NUMBER, number)
            .putExtra(CallConfirmActivity.EXTRA_NAME, name).putExtra(CallConfirmActivity.EXTRA_REASON, reason)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pi = PendingIntent.getActivity(ctx, ID_CALL, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        if (canPost(ctx)) {
            val n = NotificationCompat.Builder(ctx, CH_CALL)
                .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle("Call request")
                .setContentText("${name.ifBlank { number }}: $reason")
                .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_CALL)
                .setContentIntent(pi).setFullScreenIntent(pi, true).setAutoCancel(true).build()
            NotificationManagerCompat.from(ctx).notify(ID_CALL, n)
        }
        try { ctx.startActivity(intent) } catch (_: Exception) { /* background start blocked; notification covers it */ }
    }
}
