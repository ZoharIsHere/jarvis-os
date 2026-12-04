package com.zohar.jarvis.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.collectAsState
import androidx.core.content.ContextCompat
import com.zohar.jarvis.brief.BriefRepo
import com.zohar.jarvis.link.ChatLine
import com.zohar.jarvis.link.LinkHub
import com.zohar.jarvis.update.UpdateInfo
import com.zohar.jarvis.update.Updater
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

@Composable
fun HomeScreen(onRepair: () -> Unit, onOpenBrief: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val connected by LinkHub.connected.collectAsState()
    val chat by LinkHub.chat.collectAsState()
    val brief by BriefRepo.state.collectAsState()
    var listening by remember { mutableStateOf(false) }
    var partial by remember { mutableStateOf("") }
    var note by remember { mutableStateOf<String?>(null) }
    var lang by remember { mutableStateOf("en-US") }
    var update by remember { mutableStateOf<UpdateInfo?>(null) }
    var progress by remember { mutableStateOf<Float?>(null) }
    val list = rememberLazyListState()

    val speech = remember {
        SpeechController(
            ctx,
            onPartial = { partial = it },
            onFinal = { t ->
                listening = false; partial = ""
                LinkHub.addChat(ChatLine(false, t))
                LinkHub.send("user.say", JSONObject().put("text", t))
            },
            onError = { listening = false; partial = ""; note = it },
        )
    }
    DisposableEffect(Unit) { onDispose { speech.stop() } }

    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        note = if (ok) "Microphone ready. Hold the reactor and speak." else "Without the microphone I can only read, sir."
    }
    LaunchedEffect(Unit) { update = withContext(Dispatchers.IO) { Updater.check() } }
    LaunchedEffect(Unit) { BriefRepo.loadCached(ctx); BriefRepo.refresh(ctx) }
    LaunchedEffect(chat.size) { if (chat.isNotEmpty()) list.animateScrollToItem(chat.lastIndex) }

    Column(Modifier.fillMaxSize().background(Hud.Bg).padding(horizontal = 24.dp, vertical = 20.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
            Text("JARVIS", style = Hud.Title)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                BlinkDot(connected)
                Text(if (connected) "LINKED" else "OFFLINE", style = Hud.Label)
            }
        }
        update?.let { u ->
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth().border(1.dp, Hud.Amber.copy(alpha = 0.6f)).padding(12.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(progress?.let { "DOWNLOADING ${(it * 100).toInt()}%" } ?: "UPDATE ${u.versionName} AVAILABLE", style = Hud.Label.copy(color = Hud.Amber))
                if (progress == null) HudButton("Install", {
                    progress = 0f
                    scope.launch {
                        try {
                            val f = withContext(Dispatchers.IO) { Updater.download(ctx, u) { p -> progress = p } }
                            Updater.install(ctx, f)
                        } catch (e: Exception) { note = "Update failed: ${e.message}" }
                        progress = null
                    }
                }, color = Hud.Amber)
            }
        }

        // Entry to the morning brief (also the destination of the 06:30 notification).
        Spacer(Modifier.height(12.dp))
        Row(
            Modifier.fillMaxWidth().border(1.dp, Hud.Hair).clickable(onClickLabel = "Open the daily brief", onClick = onOpenBrief)
                .heightIn(min = 52.dp).padding(horizontal = 14.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("DAILY BRIEF" + (brief.brief?.issue?.let { "  ·  ISSUE $it" } ?: ""), style = Hud.Label.copy(color = Hud.Text))
            Text("OPEN", style = Hud.Button)
        }

        Box(Modifier.fillMaxWidth().height(300.dp), contentAlignment = Alignment.Center) {
            ArcReactor(
                Modifier.size(260.dp).pointerInput(lang) {
                    detectTapGestures(onPress = {
                        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                            askMic.launch(Manifest.permission.RECORD_AUDIO)
                        } else {
                            listening = true; note = null; partial = ""
                            speech.start(lang)
                            tryAwaitRelease()
                            speech.finish()
                        }
                    })
                },
                energy = if (listening) 1f else 0.15f,
            )
        }
        Text(
            when {
                listening -> partial.ifBlank { "LISTENING..." }.uppercase()
                note != null -> note!!.uppercase()
                else -> "HOLD THE REACTOR TO SPEAK"
            },
            style = Hud.Label.copy(color = if (listening) Hud.Cyan else Hud.TextDim), modifier = Modifier.align(Alignment.CenterHorizontally),
        )
        Row(Modifier.align(Alignment.CenterHorizontally).padding(vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            LangChip("EN", lang == "en-US") { lang = "en-US" }
            LangChip("HE", lang == "he-IL") { lang = "he-IL" }
        }
        LazyColumn(Modifier.fillMaxWidth().height(170.dp), state = list, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(chat) { l ->
                Text(
                    (if (l.fromJarvis) "JARVIS  " else "YOU  ") + l.text,
                    style = Hud.Body.copy(color = if (l.fromJarvis) Hud.Cyan else Hud.Text),
                )
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
            Text("RE-PAIR", style = Hud.Label, modifier = Modifier.clickable(onClick = onRepair).padding(6.dp))
        }
    }
}

@Composable
private fun LangChip(text: String, on: Boolean, onClick: () -> Unit) {
    Box(Modifier.border(1.dp, if (on) Hud.Cyan else Hud.Hair).clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 6.dp)) {
        Text(text, style = Hud.Label.copy(color = if (on) Hud.Cyan else Hud.TextDim))
    }
}
