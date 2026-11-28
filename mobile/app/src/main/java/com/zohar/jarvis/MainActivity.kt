package com.zohar.jarvis

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.zohar.jarvis.alarm.AlarmScheduler
import com.zohar.jarvis.link.LinkService
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.link.Store.onboarded
import com.zohar.jarvis.ui.HomeScreen
import com.zohar.jarvis.ui.JarvisTheme
import com.zohar.jarvis.ui.OnboardingScreen
import com.zohar.jarvis.ui.PairScreen
import com.zohar.jarvis.ui.parsePairUri

private enum class Stage { ONBOARD, PAIR, HOME }

class MainActivity : ComponentActivity() {
    private var deepLink by mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        deepLink = intent?.dataString
        setContent {
            JarvisTheme {
                val ctx = LocalContext.current
                var stage by remember {
                    mutableStateOf(
                        when {
                            !ctx.onboarded -> Stage.ONBOARD
                            Store.pairing(ctx) == null -> Stage.PAIR
                            else -> Stage.HOME
                        },
                    )
                }
                var tick by remember { mutableIntStateOf(0) }
                val owner = LocalLifecycleOwner.current
                DisposableEffect(owner) {
                    val o = LifecycleEventObserver { _, e -> if (e == Lifecycle.Event.ON_RESUME) tick++ }
                    owner.lifecycle.addObserver(o); onDispose { owner.lifecycle.removeObserver(o) }
                }
                fun pair(p: com.zohar.jarvis.link.Pairing) {
                    Store.savePairing(ctx, p)
                    LinkService.start(ctx)
                    stage = if (ctx.onboarded) Stage.HOME else Stage.ONBOARD
                }
                // jarvis://pair?... opened from the camera app or a tapped link. It never pairs by itself: it only
                // pre-fills the pair screen (which shows the key fingerprint and waits for an explicit tap), and it
                // is ignored while a pairing exists (re-pairing must be started from Settings, which clears it).
                var prefill by remember { mutableStateOf<com.zohar.jarvis.link.Pairing?>(null) }
                LaunchedEffect(deepLink) {
                    val raw = deepLink ?: return@LaunchedEffect
                    deepLink = null
                    if (!com.zohar.jarvis.link.PairLink.deepLinkAllowed(Store.pairing(ctx) != null)) return@LaunchedEffect
                    prefill = parsePairUri(raw)
                }
                when (stage) {
                    Stage.ONBOARD -> OnboardingScreen(tick) { ctx.onboarded = true; stage = if (Store.pairing(ctx) == null) Stage.PAIR else Stage.HOME }
                    Stage.PAIR -> PairScreen(prefill = prefill, onPaired = { prefill = null; pair(it) })
                    Stage.HOME -> {
                        DisposableEffect(Unit) { LinkService.start(ctx); AlarmScheduler.rescheduleAll(ctx); onDispose { } }
                        HomeScreen(onRepair = { LinkService.stop(ctx); Store.clearPairing(ctx); stage = Stage.PAIR })
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        deepLink = intent.dataString
    }
}
