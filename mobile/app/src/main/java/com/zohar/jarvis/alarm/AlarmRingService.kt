package com.zohar.jarvis.alarm

import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.speech.tts.TextToSpeech
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.zohar.jarvis.R
import com.zohar.jarvis.util.Notifier
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Rings the wake alarm: escalating volume on the alarm stream, vibration, JARVIS voice line. */
class AlarmRingService : Service(), TextToSpeech.OnInitListener {
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var wake: PowerManager.WakeLock? = null
    private var startedAt = 0L
    private var label = ""
    private var round = 0
    private var originalAlarmVol = -1

    private val ramp = object : Runnable {
        override fun run() {
            val t = (System.currentTimeMillis() - startedAt) / 1000.0
            val v = (0.12 + 0.88 * (t / RAMP_SECONDS)).coerceIn(0.12, 1.0).toFloat()
            player?.setVolume(v, v)
            if (v < 1f) main.postDelayed(this, 1000)
        }
    }
    private val speakLoop = object : Runnable {
        override fun run() {
            speak(); round++
            main.postDelayed(this, 40_000)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdown(); return START_NOT_STICKY
        }
        val id = intent?.getStringExtra(EXTRA_ID) ?: "wake-now"
        label = intent?.getStringExtra(EXTRA_LABEL).orEmpty()
        AlarmState.activeId = id
        AlarmState.label = label
        val full = PendingIntent.getActivity(
            this, 1, Intent(this, AlarmActivity::class.java).putExtra(EXTRA_ID, id).putExtra(EXTRA_LABEL, label)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val n = NotificationCompat.Builder(this, Notifier.CH_ALARM)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle("Wake-up, sir")
            .setContentText(label.ifBlank { "Slide to dismiss" })
            .setCategory(NotificationCompat.CATEGORY_ALARM).setPriority(NotificationCompat.PRIORITY_MAX)
            .setOngoing(true).setContentIntent(full).setFullScreenIntent(full, true).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(Notifier.ID_ALARM, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
        else startForeground(Notifier.ID_ALARM, n)
        try { startActivity(Intent(this, AlarmActivity::class.java).putExtra(EXTRA_ID, id).putExtra(EXTRA_LABEL, label).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: Exception) {}
        beginRinging()
        return START_NOT_STICKY
    }

    private fun beginRinging() {
        main.removeCallbacksAndMessages(null)
        stopSound()
        val pm = getSystemService(PowerManager::class.java)
        wake?.takeIf { it.isHeld }?.release()
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jarvis:alarm").apply { acquire(30 * 60_000L) }
        startedAt = System.currentTimeMillis()
        round = 0

        val am = getSystemService(AudioManager::class.java)
        if (originalAlarmVol < 0) originalAlarmVol = am.getStreamVolume(AudioManager.STREAM_ALARM)
        val max = am.getStreamMaxVolume(AudioManager.STREAM_ALARM)
        if (am.getStreamVolume(AudioManager.STREAM_ALARM) < (max * 0.7).toInt()) am.setStreamVolume(AudioManager.STREAM_ALARM, (max * 0.7).toInt(), 0)

        try {
            val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM) ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            player = MediaPlayer().apply {
                setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
                setDataSource(this@AlarmRingService, uri)
                isLooping = true
                setVolume(0.12f, 0.12f)
                prepare(); start()
            }
        } catch (_: Exception) { /* vibration + TTS still run */ }
        main.post(ramp)

        val vib = if (Build.VERSION.SDK_INT >= 31) getSystemService(VibratorManager::class.java).defaultVibrator else @Suppress("DEPRECATION") getSystemService(Vibrator::class.java)
        vib.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 600, 400, 600, 400, 1200, 800), 0), AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build())

        if (tts == null) tts = TextToSpeech(this, this) else if (ttsReady) main.postDelayed(speakLoop, 3000)
    }

    override fun onInit(status: Int) {
        val t = tts ?: return
        if (status != TextToSpeech.SUCCESS) return
        t.language = Locale.getDefault().takeIf { t.isLanguageAvailable(it) >= TextToSpeech.LANG_AVAILABLE } ?: Locale.US
        t.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        ttsReady = true
        main.postDelayed(speakLoop, 3000)
    }

    private fun speak() {
        val t = tts ?: return
        val time = SimpleDateFormat("h:mm", Locale.US).format(Date())
        val line = when {
            round == 0 -> "Good morning, sir. It's $time." + if (label.isNotBlank()) " $label." else ""
            round < 3 -> "Sir, it is $time. Time to get up."
            else -> "Sir. $time. I will not stop. Slide to dismiss."
        }
        t.speak(line, TextToSpeech.QUEUE_FLUSH, null, "wake-$round")
    }

    private fun stopSound() {
        try { player?.stop() } catch (_: Exception) {}
        player?.release(); player = null
        val vib = if (Build.VERSION.SDK_INT >= 31) getSystemService(VibratorManager::class.java).defaultVibrator else @Suppress("DEPRECATION") getSystemService(Vibrator::class.java)
        vib.cancel()
    }

    private fun shutdown() {
        main.removeCallbacksAndMessages(null)
        stopSound()
        tts?.stop(); tts?.shutdown(); tts = null
        wake?.takeIf { it.isHeld }?.release()
        if (originalAlarmVol >= 0) {
            getSystemService(AudioManager::class.java).setStreamVolume(AudioManager.STREAM_ALARM, originalAlarmVol, 0)
            originalAlarmVol = -1
        }
        AlarmState.activeId = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        if (AlarmState.activeId != null) shutdown()
        super.onDestroy()
    }

    companion object {
        const val ACTION_STOP = "com.zohar.jarvis.ALARM_STOP"
        const val EXTRA_ID = "id"
        const val EXTRA_LABEL = "label"
        private const val RAMP_SECONDS = 90.0

        fun start(ctx: Context, id: String, label: String) {
            ContextCompat.startForegroundService(ctx, Intent(ctx, AlarmRingService::class.java).putExtra(EXTRA_ID, id).putExtra(EXTRA_LABEL, label))
        }

        fun stop(ctx: Context) {
            ctx.startService(Intent(ctx, AlarmRingService::class.java).setAction(ACTION_STOP))
        }
    }
}

object AlarmState {
    @Volatile var activeId: String? = null
    @Volatile var label: String = ""
}
