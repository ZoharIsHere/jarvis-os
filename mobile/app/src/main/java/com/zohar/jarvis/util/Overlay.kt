package com.zohar.jarvis.util

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import android.widget.TextView

/** Optional transient HUD-style banner shown over other apps (needs "display over other apps"). */
object Overlay {
    private val main = Handler(Looper.getMainLooper())

    fun show(ctx: Context, text: String, durationMs: Long = 6000) {
        if (!Settings.canDrawOverlays(ctx)) return
        main.post {
            try {
                val wm = ctx.getSystemService(Context.WINDOW_SERVICE) as WindowManager
                val tv = TextView(ctx).apply {
                    this.text = text.uppercase()
                    setTextColor(Color.parseColor("#35E0FF"))
                    textSize = 15f
                    letterSpacing = 0.12f
                    typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
                    gravity = Gravity.CENTER
                    setPadding(48, 36, 48, 36)
                    background = GradientDrawable().apply {
                        setColor(Color.parseColor("#E604070A")); setStroke(2, Color.parseColor("#35E0FF")); cornerRadius = 0f
                    }
                }
                val lp = WindowManager.LayoutParams(
                    WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT,
                    WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
                    PixelFormat.TRANSLUCENT,
                ).apply { gravity = Gravity.TOP; y = 120 }
                wm.addView(tv, lp)
                main.postDelayed({ try { wm.removeView(tv) } catch (_: Exception) {} }, durationMs)
            } catch (_: Exception) {
            }
        }
    }
}
