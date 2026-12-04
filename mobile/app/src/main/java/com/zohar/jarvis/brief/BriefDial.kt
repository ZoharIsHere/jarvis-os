package com.zohar.jarvis.brief

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp

/** One arc on the dial, in minutes after midnight. */
private data class Arc(val from: Int, val sweep: Int)

/**
 * The tilted 24 h day dial. Geometry is the spec's SVG (viewBox 360, drawn at 340 dp, rotateX 54° under a 900 px
 * perspective): daylight band r112, hour ticks r150, track r132 with sleep and today's events, cyan needle to now.
 * [needleDeg] is animated by the caller (once per open).
 */
@Composable
fun DayDial(brief: Brief, needleDeg: Float, nowLabel: String) {
    val measurer = rememberTextMeasurer()
    val sleep = brief.dial?.sleep?.let { s -> Arc(Hhmm.minutes(s.start)!!, Hhmm.sweep(Hhmm.minutes(s.start)!!, Hhmm.minutes(s.end)!!)) }
    val day = brief.dial?.daylight?.let { d -> Arc(Hhmm.minutes(d.sunrise)!!, Hhmm.sweep(Hhmm.minutes(d.sunrise)!!, Hhmm.minutes(d.sunset)!!)) }
    val events = remember(brief) {
        brief.today.map { e ->
            val a = Hhmm.minutes(e.start)!!
            val b = e.end?.let { Hhmm.minutes(it) }
            Arc(a, (if (b != null) Hhmm.sweep(a, b) else 30).coerceAtLeast(10))
        }
    }
    val description = remember(brief, nowLabel) {
        buildString {
            append("היום שלך על שעון 24 שעות")
            val parts = mutableListOf<String>()
            brief.dial?.sleep?.let { parts += "שינה עד ${it.end}" }
            brief.today.forEach { parts += "${it.title} ב-${it.start}" }
            parts += "עכשיו $nowLabel"
            append(": "); append(parts.joinToString(", "))
        }
    }
    val labelStyle = B.tm(13f, color = B.Ter)

    Box(Modifier.fillMaxWidth().padding(top = 6.dp).height(230.dp), contentAlignment = Alignment.Center) {
        Canvas(
            Modifier
                .requiredSize(340.dp)
                .graphicsLayer {
                    rotationX = 54f
                    // CSS perspective 900px. Compose camera distance is in units of 72 dp (it is scaled by density).
                    cameraDistance = 900f / 72f
                }
                .semantics { contentDescription = description },
        ) {
            val s = size.width / 360f
            val c = center

            day?.let { arc(it, 112f, 22f, B.DialDay, s) }

            // 24 hour ticks (r150, 8 long, 1 wide) and 4 major ticks (16 long, 2 wide) at 00/06/12/18
            for (h in 0 until 24) tick(h * 15f, 150f, 8f, 1f, B.Edge, s)
            for (h in 0 until 4) tick(h * 90f, 150f, 16f, 2f, B.Ter, s)

            drawCircle(B.Rule, 132f * s, c, style = Stroke(1f * s))
            sleep?.let { arc(it, 132f, 10f, B.DialSleep, s) }
            events.forEach { arc(it, 132f, 10f, B.Sec, s) }

            rotate(needleDeg, c) {
                val tip = Offset(c.x, c.y - 154f * s)
                drawLine(B.Cyan, c, tip, 2.5f * s, cap = StrokeCap.Round)
                drawCircle(B.Cyan, 5f * s, tip)
            }
            drawCircle(B.Ground, 6f * s, c)
            drawCircle(B.Cyan, 6f * s, c, style = Stroke(2f * s))

            // hour labels, text-anchor middle at the SVG baselines
            val st = labelStyle.copy(fontSize = (13f * s).toSp())
            listOf("00" to Offset(180f, 13f), "06" to Offset(350f, 185f), "12" to Offset(180f, 357f), "18" to Offset(10f, 185f)).forEach { (t, p) ->
                val r = measurer.measure(t, st)
                drawText(r, topLeft = Offset(p.x * s - r.size.width / 2f, p.y * s - r.firstBaseline))
            }
        }
    }
}

private fun DrawScope.arc(a: Arc, r: Float, w: Float, color: Color, s: Float) {
    val rr = r * s
    drawArc(
        color, startAngle = -90f + Hhmm.angle(a.from), sweepAngle = a.sweep / 1440f * 360f, useCenter = false,
        topLeft = Offset(center.x - rr, center.y - rr), size = Size(rr * 2, rr * 2), style = Stroke(w * s),
    )
}

private fun DrawScope.tick(deg: Float, r: Float, len: Float, w: Float, color: Color, s: Float) {
    rotate(deg, center) {
        drawLine(color, Offset(center.x, center.y - (r + len / 2) * s), Offset(center.x, center.y - (r - len / 2) * s), w * s)
    }
}
