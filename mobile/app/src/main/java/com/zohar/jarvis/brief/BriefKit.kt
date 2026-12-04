package com.zohar.jarvis.brief

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import com.zohar.jarvis.R

/** Design tokens of the Round 9 brief (docs/brief-design/phone.dc.html). Cyan = tappable or "now"; amber = deadlines. */
object B {
    val Ground = Color(0xFF07090C)
    val Rule = Color(0xFF1A212A)
    val Ink = Color(0xFFE6EDF2)
    val Sec = Color(0xFFA9B4BE)
    val Ter = Color(0xFF8B96A1)
    val Cyan = Color(0xFF45D0F5)
    val Amber = Color(0xFFF2A541)
    val Edge = Color(0xFF26303B)          // button outlines, pull-quote rules
    val Panel = Color(0xFF0D1117)         // the two spec cards: briefing and "בקצרה"
    val PanelInk = Color(0xFFC3CCD4)
    val ReadInk = Color(0xFFC9D1D8)
    val Dash = Color(0xFF4A5663)
    val Track = Color(0xFF161C24)
    val DialDay = Color(0xFF10151C)
    val DialSleep = Color(0xFF33404D)

    val Plex = FontFamily(
        Font(R.font.plex_hebrew_regular, FontWeight.Normal),
        Font(R.font.plex_hebrew_medium, FontWeight.Medium),
        Font(R.font.plex_hebrew_bold, FontWeight.Bold),
    )
    val Tomorrow = FontFamily(
        Font(R.font.tomorrow_regular, FontWeight.Normal),
        Font(R.font.tomorrow_medium, FontWeight.Medium),
        Font(R.font.tomorrow_semibold, FontWeight.SemiBold),
        Font(R.font.tomorrow_bold, FontWeight.Bold),
    )

    /** CSS-like line boxes: half-leading split evenly above and below. */
    private val Leading = LineHeightStyle(LineHeightStyle.Alignment.Center, LineHeightStyle.Trim.None)

    /** Hebrew text. [lh] is the CSS unitless line-height. */
    fun he(size: Float, weight: FontWeight = FontWeight.Normal, color: Color = Ink, lh: Float? = null, ls: Float = 0f) = TextStyle(
        fontFamily = Plex, fontWeight = weight, fontSize = size.sp, color = color,
        lineHeight = lh?.let { (size * it).sp } ?: TextUnit.Unspecified, letterSpacing = ls.em, lineHeightStyle = Leading,
    )

    /** Latin readouts (Tomorrow, always LTR). */
    fun tm(size: Float, weight: FontWeight = FontWeight.Normal, color: Color = Ink, ls: Float = 0f) = TextStyle(
        fontFamily = Tomorrow, fontWeight = weight, fontSize = size.sp, color = color, letterSpacing = ls.em,
        textDirection = TextDirection.Ltr, lineHeightStyle = Leading,
    )

    val Ease = CubicBezierEasing(0.16f, 1f, 0.3f, 1f)
    val EaseInOut = CubicBezierEasing(0.42f, 0f, 0.58f, 1f)
    val Card = RoundedCornerShape(12.dp)
    val Btn = RoundedCornerShape(10.dp)
}

/** True when the user turned animations off (Settings > Accessibility > Remove animations). */
val LocalReducedMotion = staticCompositionLocalOf { false }

fun reducedMotion(ctx: Context): Boolean =
    Settings.Global.getFloat(ctx.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f

/** Opens an http(s) link from the brief in the browser. Anything else (javascript:, intent:, file:) is ignored. */
fun openLink(ctx: Context, url: String) {
    val u = Uri.parse(url)
    if (u.scheme != "https" && u.scheme != "http") return
    try {
        ctx.startActivity(Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
    }
}

/** The spec's .btn: no ripple (no glow), presses scale to .97 in 120 ms. */
@Composable
fun Modifier.press(onClick: () -> Unit, role: Role = Role.Button, label: String? = null): Modifier {
    val src = remember { MutableInteractionSource() }
    val pressed by src.collectIsPressedAsState()
    val reduced = LocalReducedMotion.current
    val s by animateFloatAsState(if (pressed && !reduced) 0.97f else 1f, tween(120), label = "press")
    return this
        .graphicsLayer { scaleX = s; scaleY = s }
        .clickable(interactionSource = src, indication = null, role = role, onClickLabel = label, onClick = onClick)
}

fun Modifier.ruleTop(color: Color = B.Rule): Modifier = drawBehind { drawRect(color, Offset.Zero, Size(size.width, 1.dp.toPx())) }
fun Modifier.ruleBottom(color: Color = B.Rule): Modifier = drawBehind {
    val h = 1.dp.toPx(); drawRect(color, Offset(0f, size.height - h), Size(size.width, h))
}

/** Left rule independent of layout direction (readout strip columns). */
fun Modifier.ruleLeft(color: Color = B.Rule): Modifier = drawBehind { drawRect(color, Offset.Zero, Size(1.dp.toPx(), size.height)) }

/** HUD corner brackets: 18 dp arms, 2 dp, cyan. */
fun Modifier.cornerBrackets(color: Color = B.Cyan): Modifier = drawBehind {
    val a = 18.dp.toPx(); val w = 2.dp.toPx(); val r = size.width; val b = size.height
    // top-left, top-right, bottom-left, bottom-right
    drawRect(color, Offset(0f, 0f), Size(a, w)); drawRect(color, Offset(0f, 0f), Size(w, a))
    drawRect(color, Offset(r - a, 0f), Size(a, w)); drawRect(color, Offset(r - w, 0f), Size(w, a))
    drawRect(color, Offset(0f, b - w), Size(a, w)); drawRect(color, Offset(0f, b - a), Size(w, a))
    drawRect(color, Offset(r - a, b - w), Size(a, w)); drawRect(color, Offset(r - w, b - a), Size(w, a))
}

@Composable
fun Ltr(content: @Composable () -> Unit) = CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr, content = content)

@Composable
fun Rtl(content: @Composable () -> Unit) = CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl, content = content)

/** Section header: number, title, hairline, count. */
@Composable
fun SectionHead(no: String, title: String, count: String? = null, bottom: Dp = 6.dp, kicker: Boolean = false) {
    Row(Modifier.fillMaxWidth().padding(bottom = bottom), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(no, style = B.tm(14f, FontWeight.SemiBold, B.Ter))
        Text(title, style = if (kicker) B.he(15f, color = B.Sec) else B.he(22f, FontWeight.Bold))
        Box(Modifier.weight(1f).height(1.dp).background(B.Rule))
        if (count != null) Text(count, style = B.tm(13f, color = B.Ter))
    }
}

/** The one filled cyan button per screen. */
@Composable
fun FilledButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, minHeight: Dp = 46.dp) {
    Box(
        modifier.press(onClick).heightIn(min = minHeight).background(B.Cyan, B.Btn).padding(horizontal = 18.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text, style = B.he(15f, FontWeight.Bold, B.Ground)) }
}

/** Hairline-outlined button (#26303B), radius 10. */
@Composable
fun OutlineButton(onClick: () -> Unit, modifier: Modifier = Modifier, minHeight: Dp = 44.dp, label: String? = null, content: @Composable BoxScope.() -> Unit) {
    Box(
        modifier.press(onClick, label = label).heightIn(min = minHeight).border(1.dp, B.Edge, B.Btn),
        contentAlignment = Alignment.Center, content = content,
    )
}

/** Cyan text link with a 44 dp tap target. */
@Composable
fun TextLink(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, size: Float = 16f, weight: FontWeight = FontWeight.Normal, underline: Boolean = true) {
    Box(modifier.press(onClick, role = Role.Button).heightIn(min = 44.dp), contentAlignment = Alignment.CenterStart) {
        Text(text, style = B.he(size, weight, B.Cyan).copy(textDecoration = if (underline) TextDecoration.Underline else null))
    }
}

/** Bullet row used by the briefing points and "בקצרה": 8x2 dash then text. */
@Composable
fun DashRow(text: String, style: TextStyle, dashTop: Dp) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Box(Modifier.padding(top = dashTop).width(8.dp).height(2.dp).background(B.Dash))
        Text(text, style = style, modifier = Modifier.weight(1f))
    }
}

/** Thin gauge: 4 dp track, fill from the reading start (right in RTL). */
@Composable
fun Gauge(label: String, value: String, fraction: Float?) {
    Column {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(label, style = B.he(15f, color = B.Sec), modifier = Modifier.weight(1f).alignByBaseline())
            Text(value, style = B.tm(20f, FontWeight.SemiBold), modifier = Modifier.alignByBaseline())
        }
        if (fraction != null) {
            Box(Modifier.padding(top = 6.dp).fillMaxWidth().height(4.dp).background(B.Rule, RoundedCornerShape(2.dp))) {
                Box(Modifier.fillMaxWidth(fraction).height(4.dp).background(B.Sec, RoundedCornerShape(2.dp)))
            }
        }
    }
}
