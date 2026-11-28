package com.zohar.jarvis.ui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/** Concentric rotating hairline rings. [energy] 0..1 speeds up and brightens the core. */
@Composable
fun ArcReactor(modifier: Modifier = Modifier, energy: Float = 0.2f, color: Color = Hud.Cyan) {
    val t = rememberInfiniteTransition(label = "reactor")
    val speed = 1f + energy * 3f
    val a by t.animateFloat(0f, 360f, infiniteRepeatable(tween((24000 / speed).toInt(), easing = LinearEasing)), label = "a")
    val b by t.animateFloat(360f, 0f, infiniteRepeatable(tween((16000 / speed).toInt(), easing = LinearEasing)), label = "b")
    val c by t.animateFloat(0f, 360f, infiniteRepeatable(tween((9000 / speed).toInt(), easing = LinearEasing)), label = "c")
    val pulse by t.animateFloat(0.55f, 1f, infiniteRepeatable(tween((2200 / speed).toInt()), RepeatMode.Reverse), label = "p")
    Canvas(modifier) {
        val c0 = center
        val r = size.minDimension / 2f
        val hair = 1.dp.toPx()
        drawCircle(color.copy(alpha = 0.55f), r * 0.98f, c0, style = Stroke(hair))
        rotate(a, c0) {
            drawCircle(color.copy(alpha = 0.8f), r * 0.88f, c0, style = Stroke(hair * 1.4f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(r * 0.35f, r * 0.12f, r * 0.04f, r * 0.12f))))
        }
        rotate(b, c0) {
            drawCircle(color.copy(alpha = 0.6f), r * 0.72f, c0, style = Stroke(hair, pathEffect = PathEffect.dashPathEffect(floatArrayOf(r * 0.05f, r * 0.09f))))
        }
        rotate(c, c0) {
            drawArc(color, 0f, 70f, false, c0 - Offset(r * 0.56f, r * 0.56f), Size(r * 1.12f, r * 1.12f), style = Stroke(hair * 2f))
            drawArc(color, 180f, 70f, false, c0 - Offset(r * 0.56f, r * 0.56f), Size(r * 1.12f, r * 1.12f), style = Stroke(hair * 2f))
        }
        drawCircle(color.copy(alpha = 0.35f), r * 0.38f, c0, style = Stroke(hair))
        drawCircle(color.copy(alpha = 0.25f * pulse), r * (0.2f + 0.08f * energy), c0)
        drawCircle(color.copy(alpha = pulse), r * 0.14f, c0, style = Stroke(hair * 2f))
        for (i in 0 until 12) {
            rotate(i * 30f, c0) { drawLine(color.copy(alpha = 0.5f), Offset(c0.x, c0.y - r * 0.98f), Offset(c0.x, c0.y - r * 0.92f), hair) }
        }
    }
}

/** A deliberate slide gesture (never a tap). Calls [onConfirm] once the thumb passes 88% of the track. */
@Composable
fun SlideToConfirm(label: String, onConfirm: () -> Unit, modifier: Modifier = Modifier, accent: Color = Hud.Cyan) {
    val density = LocalDensity.current
    val thumb = 64.dp
    var trackPx by remember { mutableStateOf(0) }
    val thumbPx = with(density) { thumb.toPx() }
    val offset = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    var fired by remember { mutableStateOf(false) }
    val maxTravel = (trackPx - thumbPx).coerceAtLeast(1f)
    val progress = (offset.value / maxTravel).coerceIn(0f, 1f)

    Box(
        modifier
            .fillMaxWidth().height(thumb)
            .border(1.dp, accent.copy(alpha = 0.6f))
            .onSizeChanged { trackPx = it.width }
            .drawBehind { drawRect(accent.copy(alpha = 0.18f * progress), size = Size(offset.value + thumbPx, size.height)) },
    ) {
        Text(label.uppercase(), style = Hud.Button.copy(color = accent.copy(alpha = 1f - progress)), modifier = Modifier.align(Alignment.Center))
        Box(
            Modifier
                .offset { IntOffset(offset.value.roundToInt(), 0) }
                .size(thumb)
                .border(1.dp, accent)
                .pointerInput(maxTravel) {
                    detectHorizontalDragGestures(
                        onDragEnd = {
                            scope.launch {
                                if (offset.value / maxTravel >= 0.88f && !fired) { fired = true; offset.snapTo(maxTravel); onConfirm() }
                                else offset.animateTo(0f, tween(180))
                            }
                        },
                        onDragCancel = { scope.launch { offset.animateTo(0f, tween(180)) } },
                    ) { change, drag ->
                        change.consume()
                        scope.launch { offset.snapTo((offset.value + drag).coerceIn(0f, maxTravel)) }
                    }
                },
            contentAlignment = Alignment.Center,
        ) { Text("»", style = Hud.Title.copy(color = accent)) }
    }
}

@Composable
fun HudButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, color: Color = Hud.Cyan, enabled: Boolean = true) {
    Box(
        modifier.border(1.dp, color.copy(alpha = if (enabled) 0.8f else 0.25f)).alpha(if (enabled) 1f else 0.5f)
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = 22.dp, vertical = 14.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text.uppercase(), style = Hud.Button.copy(color = color)) }
}

@Composable
fun BlinkDot(on: Boolean, modifier: Modifier = Modifier) {
    val t = rememberInfiniteTransition(label = "dot")
    val a by t.animateFloat(0.3f, 1f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "a")
    Box(modifier.size(8.dp).alpha(if (on) a else 1f).drawBehind { drawCircle(if (on) Hud.Cyan else Hud.Amber) })
}
