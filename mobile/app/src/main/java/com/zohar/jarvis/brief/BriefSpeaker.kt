package com.zohar.jarvis.brief

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale

/** Reads the opening note aloud with Android TextToSpeech in Hebrew. [available] false hides the listen button. */
class BriefSpeaker(ctx: Context) {
    private val main = Handler(Looper.getMainLooper())
    private val _available = MutableStateFlow<Boolean?>(null)
    val available: StateFlow<Boolean?> = _available.asStateFlow()
    private val _speaking = MutableStateFlow(false)
    val speaking: StateFlow<Boolean> = _speaking.asStateFlow()
    private var tts: TextToSpeech? = null

    init {
        // The init callback is re-posted so it always runs after the constructor has assigned [tts].
        tts = TextToSpeech(ctx.applicationContext) { st -> main.post { onInit(st) } }
    }

    private fun onInit(status: Int) {
        val t = tts ?: return
        val ok = status == TextToSpeech.SUCCESS && t.isLanguageAvailable(HEBREW) >= TextToSpeech.LANG_AVAILABLE
        if (ok) {
            t.language = HEBREW
            t.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) { _speaking.value = true }
                override fun onDone(utteranceId: String?) { _speaking.value = false }
                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) { _speaking.value = false }
                override fun onError(utteranceId: String?, errorCode: Int) { _speaking.value = false }
                override fun onStop(utteranceId: String?, interrupted: Boolean) { _speaking.value = false }
            })
        }
        _available.value = ok
    }

    fun toggle(text: String) = if (_speaking.value) stop() else speak(text)

    fun speak(text: String) {
        val t = tts ?: return
        if (_available.value != true || text.isBlank()) return
        _speaking.value = true
        t.speak(text, TextToSpeech.QUEUE_FLUSH, null, "brief-opening")
    }

    fun stop() {
        tts?.stop()
        _speaking.value = false
    }

    fun shutdown() {
        tts?.stop()
        tts?.shutdown()
        tts = null
        _speaking.value = false
    }

    private companion object {
        val HEBREW: Locale = Locale.forLanguageTag("he-IL")
    }
}
