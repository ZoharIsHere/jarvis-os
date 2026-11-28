package com.zohar.jarvis.alarm

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import com.zohar.jarvis.MainActivity
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.link.StoredAlarm

object AlarmScheduler {
    const val ACTION = "com.zohar.jarvis.ALARM"

    private fun pi(ctx: Context, id: String, label: String = "", kind: String = "event", create: Boolean = true): PendingIntent? {
        val i = Intent(ctx, AlarmReceiver::class.java).setAction(ACTION).setData(Uri.parse("jarvis-alarm://$id"))
            .putExtra(AlarmReceiver.EXTRA_ID, id).putExtra(AlarmReceiver.EXTRA_LABEL, label).putExtra(AlarmReceiver.EXTRA_KIND, kind)
        val flags = PendingIntent.FLAG_IMMUTABLE or if (create) PendingIntent.FLAG_UPDATE_CURRENT else PendingIntent.FLAG_NO_CREATE
        return PendingIntent.getBroadcast(ctx, id.hashCode(), i, flags)
    }

    /** Exact, Doze-proof alarm via setAlarmClock (needs no extra permission). */
    fun set(ctx: Context, a: StoredAlarm): Boolean {
        val now = System.currentTimeMillis()
        var at = a.atMs
        if (at <= now) {
            if (now - at > 120_000) return false
            at = now + 1500
        }
        val am = ctx.getSystemService(AlarmManager::class.java)
        val show = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        Store.putAlarm(ctx, a.copy(atMs = at))
        am.setAlarmClock(AlarmManager.AlarmClockInfo(at, show), pi(ctx, a.id, a.label, a.kind)!!)
        return true
    }

    fun cancel(ctx: Context, id: String) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        pi(ctx, id, create = false)?.let { am.cancel(it); it.cancel() }
        Store.removeAlarm(ctx, id)
    }

    fun rescheduleAll(ctx: Context) {
        val now = System.currentTimeMillis()
        Store.alarms(ctx).values.forEach { if (it.atMs > now) set(ctx, it) else Store.removeAlarm(ctx, it.id) }
    }
}
