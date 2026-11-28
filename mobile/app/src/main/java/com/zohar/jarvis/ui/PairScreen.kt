package com.zohar.jarvis.ui

import android.Manifest
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import com.zohar.jarvis.link.Envelope
import com.zohar.jarvis.link.PairLink
import com.zohar.jarvis.link.Pairing
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/** Parses jarvis://pair?k=<b64url>&u=<https://(project).supabase.co>&a=<anon>. Returns null if malformed or off-policy. */
fun parsePairUri(raw: String): Pairing? = PairLink.parse(raw)

@Composable
fun PairScreen(prefill: Pairing? = null, onPaired: (Pairing) -> Unit) {
    val ctx = LocalContext.current
    var hasCam by remember { mutableStateOf(ContextCompat.checkSelfPermission(ctx, Manifest.permission.CAMERA) == android.content.pm.PackageManager.PERMISSION_GRANTED) }
    var error by remember { mutableStateOf<String?>(null) }
    var manual by remember { mutableStateOf("") }
    // Nothing is stored until the user compares the fingerprint with the PC and taps Pair.
    var candidate by remember(prefill) { mutableStateOf(prefill) }
    val askCam = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { hasCam = it }
    LaunchedEffect(Unit) { if (!hasCam) askCam.launch(Manifest.permission.CAMERA) }

    val handle: (String) -> Unit = { raw ->
        val p = parsePairUri(raw)
        if (p != null) { candidate = p; error = null } else error = "That code is not a valid JARVIS pairing code, sir."
    }

    val cand = candidate
    if (cand != null) {
        Column(Modifier.fillMaxSize().background(Hud.Bg).padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Text("CONFIRM PAIRING", style = Hud.Label)
            Text("Key fingerprint", style = Hud.Body)
            Text(PairLink.fingerprint(cand.key).uppercase(), style = Hud.Title)
            Text("Compare this with the key shown in the PC pair window. Pair only if they are identical.", style = Hud.Body)
            HudButton("Pair", { onPaired(cand) })
            HudButton("Cancel", { candidate = null; manual = "" }, color = Hud.Red)
        }
        return
    }
    Column(Modifier.fillMaxSize().background(Hud.Bg).padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("LINK TO PC", style = Hud.Label)
        Text("Open JARVIS on your PC, Settings, Phone, and point the camera at the code.", style = Hud.Body)
        Box(Modifier.fillMaxWidth().aspectRatio(1f).border(1.dp, Hud.Hair), contentAlignment = Alignment.Center) {
            if (hasCam) QrScanner(onCode = handle) else Text("Camera permission is needed to scan.", style = Hud.Label)
        }
        error?.let { Text(it, style = Hud.Label.copy(color = Hud.Red)) }
        Spacer(Modifier.height(4.dp))
        Text("OR PASTE THE LINK", style = Hud.Label)
        BasicTextField(
            manual, { manual = it }, singleLine = true, textStyle = Hud.Body, cursorBrush = SolidColor(Hud.Cyan),
            modifier = Modifier.fillMaxWidth().border(1.dp, Hud.Hair).padding(12.dp),
        )
        HudButton("Link", { handle(manual) }, enabled = manual.isNotBlank())
    }
}

@androidx.annotation.OptIn(androidx.camera.core.ExperimentalGetImage::class)
@Composable
private fun QrScanner(onCode: (String) -> Unit) {
    val ctx = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val executor = remember { Executors.newSingleThreadExecutor() }
    val scanner = remember { BarcodeScanning.getClient(BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()) }
    val done = remember { AtomicBoolean(false) }

    DisposableEffect(Unit) { onDispose { scanner.close(); executor.shutdown() } }

    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { c ->
            val view = PreviewView(c)
            val providerFuture = ProcessCameraProvider.getInstance(c)
            providerFuture.addListener({
                val provider = providerFuture.get()
                val preview = Preview.Builder().build().also { it.surfaceProvider = view.surfaceProvider }
                val analysis = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                analysis.setAnalyzer(executor) { proxy ->
                    val media = proxy.image
                    if (media == null || done.get()) { proxy.close(); return@setAnalyzer }
                    scanner.process(InputImage.fromMediaImage(media, proxy.imageInfo.rotationDegrees))
                        .addOnSuccessListener { codes ->
                            val raw = codes.firstNotNullOfOrNull { it.rawValue?.takeIf { v -> v.startsWith("jarvis://") } }
                            if (raw != null && done.compareAndSet(false, true)) onCode(raw)
                        }
                        .addOnCompleteListener { proxy.close() }
                }
                provider.unbindAll()
                provider.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
            }, ContextCompat.getMainExecutor(c))
            view
        },
    )
}
