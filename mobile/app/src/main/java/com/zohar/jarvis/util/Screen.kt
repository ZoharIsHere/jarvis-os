package com.zohar.jarvis.util

import android.app.Activity
import android.os.Build
import android.view.WindowManager

object Screen {
    /** Show the activity over the lock screen and light the display (API 26 compatible). */
    fun showOverLock(a: Activity) {
        if (Build.VERSION.SDK_INT >= 27) {
            a.setShowWhenLocked(true); a.setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            a.window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        a.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }
}
