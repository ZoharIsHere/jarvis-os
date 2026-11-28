package com.zohar.jarvis.alarm

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.util.Notifier

class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        val id = intent.getStringExtra(EXTRA_ID) ?: return
        val label = intent.getStringExtra(EXTRA_LABEL).orEmpty()
        val kind = intent.getStringExtra(EXTRA_KIND) ?: "event"
        Store.removeAlarm(ctx, id)
        if (kind == "wake") {
            AlarmRingService.start(ctx, id, label)
        } else {
            val title = if (kind == "focus") "Focus block, sir" else "Coming up, sir"
            Notifier.post(ctx, 6000 + (id.hashCode() and 0xfff), if (kind == "focus") Notifier.CH_FOCUS else Notifier.CH_NOTIFY, title, label.ifBlank { "Scheduled reminder" }, high = true)
        }
    }

    companion object {
        const val EXTRA_ID = "id"
        const val EXTRA_LABEL = "label"
        const val EXTRA_KIND = "kind"
    }
}
