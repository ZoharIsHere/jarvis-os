package com.zohar.jarvis.alarm

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.background
import com.zohar.jarvis.link.LinkService
import com.zohar.jarvis.ui.ArcReactor
import com.zohar.jarvis.ui.Hud
import com.zohar.jarvis.ui.JarvisTheme
import com.zohar.jarvis.ui.SlideToConfirm
import com.zohar.jarvis.util.Time
import org.json.JSONObject
import com.zohar.jarvis.link.LinkHub
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class AlarmActivity : ComponentActivity() {
    private var alarmId by mutableStateOf("")
    private var label by mutableStateOf("")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        com.zohar.jarvis.util.Screen.showOverLock(this)
        readIntent(intent)
        // Dismissal must be a deliberate slide: the back button does nothing while ringing.
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) { override fun handleOnBackPressed() {} })
        if (AlarmState.activeId == null) { finish(); return }
        setContent {
            JarvisTheme {
                Column(
                    Modifier.fillMaxSize().background(Hud.Bg).padding(28.dp),
                    verticalArrangement = Arrangement.SpaceBetween, horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("WAKE-UP PROTOCOL", style = Hud.Label, modifier = Modifier.padding(top = 24.dp))
                    Box(contentAlignment = Alignment.Center) {
                        ArcReactor(Modifier.size(320.dp), energy = 1f)
                        Text(SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date()), style = Hud.Big.copy(fontSize = 72.sp))
                    }
                    Text(label.ifBlank { "Good morning, sir." }, style = Hud.Body, textAlign = TextAlign.Center)
                    SlideToConfirm("Slide to dismiss", onConfirm = ::dismiss, modifier = Modifier.padding(bottom = 32.dp))
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        readIntent(intent)
    }

    private fun readIntent(i: Intent) {
        alarmId = i.getStringExtra(AlarmRingService.EXTRA_ID) ?: AlarmState.activeId.orEmpty()
        label = i.getStringExtra(AlarmRingService.EXTRA_LABEL) ?: AlarmState.label
    }

    private fun dismiss() {
        val id = alarmId.ifBlank { AlarmState.activeId.orEmpty() }
        AlarmRingService.stop(this)
        LinkHub.send("alarm.dismissed", JSONObject().put("id", id).put("at_iso", Time.iso(System.currentTimeMillis())))
        LinkService.start(this) // make sure the report can leave even if the service was killed
        finish()
    }
}
