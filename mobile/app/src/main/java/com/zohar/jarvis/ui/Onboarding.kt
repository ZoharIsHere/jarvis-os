package com.zohar.jarvis.ui

import android.Manifest
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.zohar.jarvis.status.StatusReporter

private class Step(
    val key: String, val title: String, val body: String, val optional: Boolean,
    val granted: (Context) -> Boolean, val request: (Context, (String) -> Unit) -> Unit,
)

private fun settingsIntent(action: String, ctx: Context, withPkg: Boolean = true): Intent =
    Intent(action).apply { if (withPkg) data = Uri.parse("package:${ctx.packageName}"); addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }

private fun perm(ctx: Context, p: String) = ContextCompat.checkSelfPermission(ctx, p) == PackageManager.PERMISSION_GRANTED

private val steps = listOf(
    Step("notif", "Notifications", "I must be able to speak to you, sir. Allow notifications so reminders and focus nudges reach you.", false,
        { c -> Build.VERSION.SDK_INT < 33 || perm(c, Manifest.permission.POST_NOTIFICATIONS) },
        { c, ask -> if (Build.VERSION.SDK_INT >= 33) ask(Manifest.permission.POST_NOTIFICATIONS) }),
    Step("fsi", "Full-screen alerts", "To wake you properly the alarm must appear over the lock screen. Allow full-screen notifications for JARVIS.", false,
        { c -> Build.VERSION.SDK_INT < 34 || c.getSystemService(NotificationManager::class.java).canUseFullScreenIntent() },
        { c, _ -> c.startActivity(settingsIntent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, c)) }),
    Step("mic", "Microphone", "So that you can speak to me instead of typing. Audio is processed by Android's own recogniser.", false,
        { c -> perm(c, Manifest.permission.RECORD_AUDIO) }, { _, ask -> ask(Manifest.permission.RECORD_AUDIO) }),
    Step("call", "Phone calls", "I will never dial without your slide. This only lets the call go straight through once you confirm.", true,
        { c -> perm(c, Manifest.permission.CALL_PHONE) }, { _, ask -> ask(Manifest.permission.CALL_PHONE) }),
    Step("usage", "Usage access", "Needed to see which app is in front, so I can keep you honest during focus blocks. I only read the app name, and only while the screen is on.", false,
        { c -> StatusReporter.hasUsageAccess(c) }, { c, _ -> c.startActivity(settingsIntent(Settings.ACTION_USAGE_ACCESS_SETTINGS, c, false)) }),
    Step("battery", "Unrestricted battery", "Android likes to put apps to sleep. Exempt me, sir, or I may miss your morning.", false,
        { c -> c.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(c.packageName) },
        { c, _ -> c.startActivity(settingsIntent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, c)) }),
    Step("overlay", "Display over other apps", "Optional. Lets a focus nudge appear on top of the app you should not be in.", true,
        { c -> Settings.canDrawOverlays(c) }, { c, _ -> c.startActivity(settingsIntent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, c)) }),
    Step("install", "Install updates", "Optional. Allows me to install my own updates when you approve them.", true,
        { c -> c.packageManager.canRequestPackageInstalls() }, { c, _ -> c.startActivity(settingsIntent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, c)) }),
)

@Composable
fun OnboardingScreen(resumeTick: Int, onDone: () -> Unit) {
    val ctx = LocalContext.current
    var skipped by remember { mutableStateOf(setOf<String>()) }
    var bump by remember { mutableIntStateOf(0) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { bump++ }

    // recomputed on resume (tick), after permission dialogs (bump) and when a step is skipped
    val remaining = remember(resumeTick, bump, skipped) { steps.filter { !it.granted(ctx) && it.key !in skipped } }
    val total = steps.size
    val index = total - remaining.size

    Column(Modifier.fillMaxSize().background(Hud.Bg).padding(28.dp), verticalArrangement = Arrangement.SpaceBetween) {
        Column {
            Text("INITIALISATION  ${index.coerceAtMost(total)}/$total", style = Hud.Label)
            Spacer(Modifier.height(20.dp))
            ArcReactor(Modifier.size(120.dp), energy = 0.3f)
        }
        val cur = remaining.firstOrNull()
        if (cur == null) {
            Column {
                Text("ALL SYSTEMS READY", style = Hud.Title)
                Spacer(Modifier.height(12.dp))
                Text("Permissions are in order, sir. Next, let us link to your PC.", style = Hud.Body)
            }
            HudButton("Continue", onDone)
        } else {
            Column {
                Text(cur.title.uppercase(), style = Hud.Title)
                Spacer(Modifier.height(12.dp))
                Text(cur.body, style = Hud.Body)
                if (cur.optional) { Spacer(Modifier.height(8.dp)); Text("OPTIONAL", style = Hud.Label) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                HudButton("Grant", { cur.request(ctx) { p -> launcher.launch(p) } })
                if (cur.optional) HudButton("Skip", { skipped = skipped + cur.key }, color = Hud.TextDim)
            }
        }
    }
}
