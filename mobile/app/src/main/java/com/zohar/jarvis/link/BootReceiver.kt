package com.zohar.jarvis.link

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.zohar.jarvis.alarm.AlarmScheduler

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        AlarmScheduler.rescheduleAll(ctx)
        LinkService.start(ctx)
    }
}
