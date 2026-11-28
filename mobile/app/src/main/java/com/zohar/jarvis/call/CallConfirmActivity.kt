package com.zohar.jarvis.call

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.core.content.ContextCompat
import com.zohar.jarvis.link.LinkHub
import com.zohar.jarvis.link.LinkService
import com.zohar.jarvis.ui.ArcReactor
import com.zohar.jarvis.ui.Hud
import com.zohar.jarvis.ui.HudButton
import com.zohar.jarvis.ui.JarvisTheme
import com.zohar.jarvis.ui.SlideToConfirm
import com.zohar.jarvis.util.Notifier
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

/** Full-screen confirmation. A call is only ever placed after a deliberate slide by the user. */
class CallConfirmActivity : ComponentActivity() {
    private var id by mutableStateOf("")
    private var number by mutableStateOf("")
    private var name by mutableStateOf("")
    private var reason by mutableStateOf("")
    private var answered = false
    private val lock = FirstRequestLock()

    private val askCallPermission = registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) { granted ->
        place(granted)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        com.zohar.jarvis.util.Screen.showOverLock(this)
        read(intent)
        if (!CallPolicy.isValidNumber(number)) {  // refuse malformed numbers (USSD, *#..#, tel: injection)
            answered = true
            report(false)
            return
        }
        setContent {
            JarvisTheme {
                Column(
                    Modifier.fillMaxSize().background(Hud.Bg).padding(28.dp),
                    verticalArrangement = Arrangement.SpaceBetween, horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("OUTGOING CALL REQUEST", style = Hud.Label, modifier = Modifier.padding(top = 24.dp))
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        ArcReactor(Modifier.size(180.dp), energy = 0.4f)
                        Spacer(Modifier.height(24.dp))
                        Text(name.ifBlank { "Unknown contact" }, style = Hud.Title, textAlign = TextAlign.Center)
                        Text(number, style = Hud.Body.copy(color = Hud.Cyan), textAlign = TextAlign.Center)
                        Spacer(Modifier.height(16.dp))
                        Text(reason.ifBlank { "No reason given." }, style = Hud.Body, textAlign = TextAlign.Center)
                        Spacer(Modifier.height(8.dp))
                        Text("JARVIS requests this call, sir. Nothing is dialled until you slide.", style = Hud.Label, textAlign = TextAlign.Center)
                    }
                    Column(Modifier.fillMaxWidth().padding(bottom = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        SlideToConfirm("Slide to call", onConfirm = ::confirm)
                        Spacer(Modifier.height(16.dp))
                        HudButton("Decline", onClick = ::decline, color = Hud.Red)
                    }
                }
            }
        }
    }

    // The screen stays locked to the first request: a later intent can never swap the number under the user.
    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent) }

    private fun read(i: Intent) {
        if (!lock.accept(i.getStringExtra(EXTRA_ID).orEmpty())) return
        id = i.getStringExtra(EXTRA_ID).orEmpty()
        number = i.getStringExtra(EXTRA_NUMBER).orEmpty()
        name = i.getStringExtra(EXTRA_NAME).orEmpty()
        reason = i.getStringExtra(EXTRA_REASON).orEmpty()
    }

    private fun confirm() {
        if (answered) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED) place(true)
        else askCallPermission.launch(Manifest.permission.CALL_PHONE)
    }

    private fun place(direct: Boolean) {
        if (answered || !CallPolicy.isValidNumber(number)) return
        answered = true
        val uri = Uri.fromParts("tel", number, null)
        val ok = try {
            startActivity(Intent(if (direct) Intent.ACTION_CALL else Intent.ACTION_DIAL, uri))
            true
        } catch (e: Exception) {
            false
        }
        report(ok)
    }

    private fun decline() { if (!answered) { answered = true; report(false) } }

    private fun report(ok: Boolean) {
        LinkHub.send("call.result", JSONObject().put("id", id).put("ok", ok))
        LinkService.start(this)
        NotificationManagerCompat.from(this).cancel(Notifier.ID_CALL)
        finish()
    }

    companion object {
        const val EXTRA_ID = "id"
        const val EXTRA_NUMBER = "number"
        const val EXTRA_NAME = "name"
        const val EXTRA_REASON = "reason"
    }
}
