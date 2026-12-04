package com.zohar.jarvis.brief

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.Canvas
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.ZoneId

/**
 * Level 2: the full article (spec: isReading branch). Back, tag and minutes; title, dek, byline; "בקצרה";
 * blocks p/h/q/steps/bars; "מה זה אומר בשבילך" in corner brackets; tappable sources; "הבא בתור".
 */
@Composable
fun ArticleScreen(brief: Brief, item: WorldItem, next: WorldItem?, onBack: () -> Unit, onNext: (WorldItem) -> Unit) {
    val a = item.article ?: return
    val ctx = LocalContext.current
    val reduced = LocalReducedMotion.current
    val zone = remember { ZoneId.systemDefault() }

    key(item.id) {
        val list = rememberLazyListState()
        // .more: fade in and settle 4 dp down, 320 ms
        val enter = remember { Animatable(if (reduced) 1f else 0f) }
        LaunchedEffect(Unit) { if (!reduced) enter.animateTo(1f, tween(320, easing = B.Ease)) }

        LazyColumn(
            Modifier.fillMaxSize().background(B.Ground).systemBarsPadding()
                .graphicsLayer { alpha = enter.value; translationY = (enter.value - 1f) * 4.dp.toPx() },
            state = list,
            contentPadding = PaddingValues(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 44.dp),
        ) {
            item("bar") {
                Row(
                    Modifier.fillMaxWidth().ruleBottom().padding(bottom = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically,
                ) {
                    BackLink(onBack)
                    Text(listOfNotNull(item.tag.ifBlank { null }, a.minutes?.let { "$it MIN" }).joinToString(" · "), style = B.tm(13f, color = B.Ter))
                }
            }
            item("head") {
                Column {
                    Text(a.title, style = B.he(32f, FontWeight.Bold, lh = 1.15f, ls = -0.015f), modifier = Modifier.padding(top = 28.dp).semantics { heading() })
                    a.dek?.let { Text(it, style = B.he(18f, color = B.Sec, lh = 1.6f), modifier = Modifier.padding(top = 14.dp)) }
                    val byline = listOfNotNull(a.by, BriefFormat.stamp(brief.generatedAt, zone))
                    if (byline.isNotEmpty()) {
                        Row(Modifier.padding(top = 14.dp)) {
                            a.by?.let { Text(if (byline.size > 1) "$it, " else it, style = B.he(14f, color = B.Ter)) }
                            BriefFormat.stamp(brief.generatedAt, zone)?.let { Text(it, style = B.tm(14f, color = B.Ter)) }
                        }
                    }
                }
            }
            if (a.tldr.isNotEmpty()) item("tldr") {
                Column(
                    Modifier.padding(top = 26.dp).fillMaxWidth().background(B.Panel, B.Card).border(1.dp, B.Rule, B.Card)
                        .padding(start = 18.dp, end = 18.dp, top = 18.dp, bottom = 14.dp),
                ) {
                    Text("בקצרה", style = B.he(15f, FontWeight.Bold))
                    a.tldr.forEach { t ->
                        Box(Modifier.padding(top = 10.dp)) { DashRow(t, B.he(16f, color = B.ReadInk, lh = 1.6f), dashTop = 12.dp) }
                    }
                }
            }
            itemsIndexed(a.blocks) { _, b -> ArticleBlock(b) }
            a.you?.let { you ->
                item("you") {
                    Column(Modifier.padding(top = 36.dp).fillMaxWidth().cornerBrackets().padding(horizontal = 20.dp, vertical = 22.dp)) {
                        Text("מה זה אומר בשבילך", style = B.he(22f, FontWeight.Bold), modifier = Modifier.semantics { heading() })
                        Text(you, style = B.he(18f, color = B.ReadInk, lh = 1.8f), modifier = Modifier.padding(top = 10.dp))
                    }
                }
            }
            if (a.sources.isNotEmpty() || a.by != null) item("sources") {
                Column(Modifier.padding(top = 32.dp).fillMaxWidth().ruleTop().padding(top = 16.dp)) {
                    Text(if (a.sources.isEmpty()) "מקורות: ${a.by}." else "מקורות", style = B.he(14f, color = B.Ter, lh = 1.6f))
                    a.sources.forEach { s -> TextLink(s.title, { openLink(ctx, s.url) }, size = 14f) }
                }
            }
            item("end") {
                Column(Modifier.padding(top = 20.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    if (next != null && next.id != item.id && next.article != null) {
                        Column(
                            Modifier.fillMaxWidth().press({ onNext(next) }).heightIn(min = 64.dp).border(1.dp, B.Edge, B.Card)
                                .padding(horizontal = 16.dp, vertical = 10.dp),
                            verticalArrangement = Arrangement.spacedBy(2.dp, Alignment.CenterVertically),
                        ) {
                            Text("הבא בתור", style = B.he(13f, color = B.Ter))
                            Text(next.article.title, style = B.he(16f, FontWeight.Bold))
                        }
                    }
                    FilledButton("חזרה לתדריך", onBack, Modifier.fillMaxWidth())
                }
            }
        }
    }
}

@Composable
private fun BackLink(onBack: () -> Unit) {
    Row(
        Modifier.press(onBack).heightIn(min = 44.dp).padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // spec chevron "M5 2l5 5-5 5": points right, which is "back" in RTL
        Canvas(Modifier.size(14.dp)) {
            val u = size.width / 14f
            val p = Path().apply { moveTo(5 * u, 2 * u); lineTo(10 * u, 7 * u); lineTo(5 * u, 12 * u) }
            drawPath(p, B.Cyan, style = Stroke(1.8f * u, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
        Text("חזרה לתדריך", style = B.he(15f, FontWeight.Medium, B.Cyan))
    }
}

@Composable
private fun ArticleBlock(b: Block) {
    when (b) {
        is Block.P -> Text(b.text, style = B.he(18f, color = B.ReadInk, lh = 1.85f), modifier = Modifier.padding(top = 20.dp))
        is Block.H -> Text(b.text, style = B.he(22f, FontWeight.Bold, lh = 1.3f), modifier = Modifier.padding(top = 36.dp).semantics { heading() })
        is Block.Q -> Text(
            b.text, style = B.he(22f, FontWeight.Medium, lh = 1.45f),
            modifier = Modifier.padding(top = 32.dp, bottom = 8.dp).fillMaxWidth().ruleTop(B.Edge).ruleBottom(B.Edge).padding(vertical = 20.dp),
        )
        is Block.Steps -> Figure(b.caption) {
            Column(Modifier.padding(top = 6.dp)) {
                b.steps.forEachIndexed { i, t ->
                    Row(Modifier.fillMaxWidth().ruleTop().padding(vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                        Text(BriefFormat.stepNo(i), style = B.tm(16f, FontWeight.SemiBold, B.Ter))
                        Text(t, style = B.he(16f, color = B.ReadInk, lh = 1.6f), modifier = Modifier.weight(1f))
                    }
                }
            }
        }
        is Block.Bars -> Figure(b.caption) {
            val widths = remember(b) { BriefFormat.barWidths(b.bars.map { it.value }, b.log) }
            b.bars.forEachIndexed { i, bar ->
                Column(Modifier.padding(top = 14.dp)) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text(bar.label, style = B.he(15f, color = B.ReadInk), modifier = Modifier.weight(1f))
                        Text(bar.display, style = B.tm(15f, FontWeight.SemiBold, if (bar.accent) B.Cyan else B.Ink))
                    }
                    Box(Modifier.padding(top = 6.dp).fillMaxWidth().height(6.dp).background(B.Track, RoundedCornerShape(3.dp))) {
                        Box(Modifier.fillMaxWidth(widths[i]).height(6.dp).background(if (bar.accent) B.Cyan else B.Sec, RoundedCornerShape(3.dp)))
                    }
                }
            }
        }
    }
}

@Composable
private fun Figure(caption: String, content: @Composable () -> Unit) {
    Column(Modifier.padding(top = 28.dp).fillMaxWidth().border(1.dp, B.Rule, B.Card).padding(18.dp)) {
        if (caption.isNotBlank()) Text(caption, style = B.he(15f, FontWeight.Bold))
        content()
    }
}
