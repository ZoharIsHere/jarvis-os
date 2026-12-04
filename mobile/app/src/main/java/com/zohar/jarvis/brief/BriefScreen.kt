package com.zohar.jarvis.brief

import android.content.Intent
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.StartOffset
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.zohar.jarvis.link.LinkHub
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.link.Store.usageAsked
import com.zohar.jarvis.status.StatusReporter
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

private val HHMM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")

/** The morning brief ("התדריך"). Whole screen RTL; Latin readouts LTR. Back closes the article, then the brief. */
@Composable
fun BriefScreen(onClose: () -> Unit) {
    val ctx = LocalContext.current
    val ui by BriefRepo.state.collectAsState()
    val reduced = remember { reducedMotion(ctx) }
    val scope = rememberCoroutineScope()

    var resume by remember { mutableIntStateOf(0) }
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val o = LifecycleEventObserver { _, e -> if (e == Lifecycle.Event.ON_RESUME) resume++ }
        owner.lifecycle.addObserver(o); onDispose { owner.lifecycle.removeObserver(o) }
    }
    LaunchedEffect(Unit) { BriefRepo.loadCached(ctx); BriefRepo.refresh(ctx) }
    LaunchedEffect(resume) { BriefRepo.refreshScreenTime(ctx) }

    var askUsage by remember { mutableStateOf(!StatusReporter.hasUsageAccess(ctx) && !ctx.usageAsked) }

    val speaker = remember { BriefSpeaker(ctx) }
    DisposableEffect(Unit) { onDispose { speaker.shutdown() } }

    var reading by rememberSaveable { mutableStateOf<String?>(null) }
    val mainList = rememberLazyListState()
    val expanded = remember { mutableStateMapOf<String, Boolean>() }
    val gradeShown = remember { mutableStateMapOf<String, Boolean>() }
    val issue = ui.brief?.issue ?: -1
    val checks = remember(issue) { mutableStateMapOf<String, Boolean>().apply { putAll(Store.briefChecks(ctx, issue)) } }

    // "now": ticks every minute; drives LOCAL and the needle
    var now by remember { mutableStateOf(ZonedDateTime.now(ZoneId.systemDefault())) }
    val needle = remember { Animatable(0f) }
    val lock = remember { Animatable(if (reduced) 1f else 0f) }
    val hasBrief = ui.brief != null
    LaunchedEffect(hasBrief) {
        if (!hasBrief) return@LaunchedEffect
        val target = Hhmm.angle(now.hour * 60 + now.minute)
        if (reduced) needle.snapTo(target) else {
            launch { delay(200); needle.animateTo(target, tween(1600, easing = B.Ease)) }
            launch { delay(500); lock.animateTo(1f, tween(900, easing = B.Ease)) }
        }
        while (true) {
            delay(60_000L - System.currentTimeMillis() % 60_000L)
            now = ZonedDateTime.now(ZoneId.systemDefault())
            if (!needle.isRunning) needle.snapTo(Hhmm.angle(now.hour * 60 + now.minute))
        }
    }

    BackHandler { if (reading != null) reading = null else onClose() }

    CompositionLocalProvider(LocalReducedMotion provides reduced, LocalLayoutDirection provides LayoutDirection.Rtl) {
        Box(Modifier.fillMaxSize().background(B.Ground)) {
            val b = ui.brief
            val article = b?.world?.firstOrNull { it.id == reading && it.article != null }
            when {
                askUsage -> UsageAsk(
                    onAllow = {
                        ctx.usageAsked = true; askUsage = false
                        try { ctx.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: Exception) {}
                    },
                    onSkip = { ctx.usageAsked = true; askUsage = false },
                )
                b == null -> EmptyBrief(ui, onRetry = { scope.launch { BriefRepo.refresh(ctx) } }, onClose = onClose)
                article != null -> {
                    val withArticles = b.world.filter { it.article != null }
                    val i = withArticles.indexOfFirst { it.id == article.id }
                    val next = if (withArticles.size > 1) withArticles[(i + 1) % withArticles.size] else null
                    ArticleScreen(b, article, next, onBack = { reading = null }, onNext = { reading = it.id })
                }
                else -> BriefMain(
                    b, ui, now, needle.value, lock.value, speaker, mainList, expanded, gradeShown, checks,
                    onRead = { reading = it },
                    onCheck = { item, done ->
                        checks[item.id] = done
                        Store.setBriefCheck(ctx, issue, item.id, done)
                        LinkHub.send("brief.check", JSONObject().put("item_id", item.id).put("done", done))
                    },
                )
            }
        }
    }
}

private const val K_MAST = "mast"
private const val K_DIAL = "dial"
private const val K_OPEN = "opening"
private const val K_INDEX = "index"
private const val K_FOOT = "footer"
private val SECTION_KEYS = listOf("s1", "s2", "s3", "s4", "s5", "s6")
private val SECTION_TITLES = listOf("הדבר האחד", "מחכים לתשובה", "לימודים", "הרגלים ומשימות", "מהעולם", "מערכות גוף")

@Composable
private fun BriefMain(
    b: Brief,
    ui: BriefUi,
    now: ZonedDateTime,
    needleDeg: Float,
    lockIn: Float,
    speaker: BriefSpeaker,
    list: LazyListState,
    expanded: SnapshotStateMap<String, Boolean>,
    gradeShown: SnapshotStateMap<String, Boolean>,
    checks: SnapshotStateMap<String, Boolean>,
    onRead: (String) -> Unit,
    onCheck: (CheckItem, Boolean) -> Unit,
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val reduced = LocalReducedMotion.current
    val zone = now.zone
    val instant = now.toInstant()

    val gauges = bodyGauges(b.body, ui.screenMinutes)
    val present = listOf(b.lead != null, b.replies.isNotEmpty(), b.school.isNotEmpty(), b.checklist.isNotEmpty(), b.world.isNotEmpty(), gauges.isNotEmpty())
    val numbers = BriefFormat.sectionNumbers(present)
    val showDial = b.dial != null || b.today.isNotEmpty()
    val keys = buildList {
        add(K_MAST); if (showDial) add(K_DIAL); add(K_OPEN)
        if (present.any { it }) add(K_INDEX)
        SECTION_KEYS.forEachIndexed { i, k -> if (present[i]) add(k) }
        add(K_FOOT)
    }
    fun jump(k: String) {
        val i = keys.indexOf(k)
        if (i >= 0) scope.launch { if (reduced) list.scrollToItem(i) else list.animateScrollToItem(i) }
    }

    LazyColumn(
        Modifier.fillMaxSize().systemBarsPadding(),
        state = list,
        contentPadding = PaddingValues(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 44.dp),
    ) {
        item(K_MAST) { Masthead(b, now) }
        if (showDial) item(K_DIAL) { DayDial(b, needleDeg, now.format(HHMM)) }
        item(K_OPEN) { Opening(b, speaker) }
        if (present.any { it }) item(K_INDEX) {
            val entries = SECTION_KEYS.indices.filter { present[it] }.map { Triple(numbers[it]!!, SECTION_TITLES[it], SECTION_KEYS[it]) }
            Index(entries, ::jump)
        }
        b.lead?.let { lead -> item("s1") { LeadSection(numbers[0]!!, lead, instant, lockIn) } }
        if (present[1]) item("s2") {
            Section {
                SectionHead(numbers[1]!!, "מחכים לתשובה", b.replies.size.toString())
                b.replies.forEach { r ->
                    Column(Modifier.padding(top = 14.dp)) {
                        Text(r.from, style = B.he(17f, FontWeight.Bold))
                        BriefFormat.replyLine(r.summary, r.whenLabel)?.let { Text(it, style = B.he(16f, color = B.Sec, lh = 1.6f), modifier = Modifier.padding(top = 4.dp)) }
                        r.action?.let { a -> TextLink(a.label, { openLink(ctx, a.url) }) }
                    }
                }
            }
        }
        if (present[2]) item("s3") {
            Section {
                SectionHead(numbers[2]!!, "לימודים", b.school.size.toString())
                b.school.forEach { s -> SchoolRow(s, instant, gradeShown[s.id] == true) { gradeShown[s.id] = gradeShown[s.id] != true } }
            }
        }
        if (present[3]) item("s4") {
            val done = b.checklist.count { checks[it.id] ?: it.done }
            Section {
                SectionHead(numbers[3]!!, "הרגלים ומשימות", "$done/${b.checklist.size}", bottom = 8.dp)
                b.checklist.forEach { c -> CheckRow(c, checks[c.id] ?: c.done) { onCheck(c, !(checks[c.id] ?: c.done)) } }
            }
        }
        if (present[4]) item("s5") {
            Section {
                SectionHead(numbers[4]!!, "מהעולם", b.world.size.toString())
                b.world.forEach { w -> WorldRow(w, expanded[w.id] == true, { expanded[w.id] = expanded[w.id] != true }, { onRead(w.id) }) }
            }
        }
        if (present[5]) item("s6") {
            Section {
                SectionHead(numbers[5]!!, "מערכות גוף", bottom = 14.dp)
                Column(verticalArrangement = Arrangement.spacedBy(16.dp)) { gauges.forEach { it() } }
            }
        }
        item(K_FOOT) { Footer(b, zone) }
    }
}

// ---------------------------------------------------------------- header

@Composable
private fun Masthead(b: Brief, now: ZonedDateTime) {
    Column(Modifier.fillMaxWidth()) {
        Ltr {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("J.A.R.V.I.S", style = B.tm(26f, FontWeight.Bold, ls = 0.22f), modifier = Modifier.alignByBaseline())
                Text("DAILY BRIEF", style = B.tm(13f, FontWeight.Medium, B.Cyan), modifier = Modifier.alignByBaseline())
            }
        }
        Text("התדריך של הבוקר, ערוך במיוחד בשבילך.", style = B.he(15f, color = B.Sec), modifier = Modifier.padding(top = 6.dp))
        Ltr {
            Row(Modifier.padding(top = 14.dp).fillMaxWidth().ruleTop().ruleBottom()) {
                Readout("ISSUE", b.issue?.toString() ?: "—", first = true)
                Readout("DATE", BriefFormat.ddMM(b.generatedAt, now.zone) ?: "—")
                Readout("LOCAL", now.format(HHMM), accent = true)
                Readout("READ", b.readMinutes?.let { "$it MIN" } ?: "—")
            }
        }
        if (BriefCodec.isStale(b.generatedAt, now.toInstant())) {
            val d = BriefFormat.ddMM(b.generatedAt, now.zone)
            Text(
                if (d != null) "זה הגיליון מ-$d. גיליון חדש לא הגיע מאז, כנראה שהמחשב היה כבוי." else "זה גיליון ישן. גיליון חדש לא הגיע מאז.",
                style = B.he(13f, color = B.Ter, lh = 1.5f), modifier = Modifier.padding(top = 10.dp),
            )
        }
    }
}

@Composable
private fun RowScope.Readout(label: String, value: String, first: Boolean = false, accent: Boolean = false) {
    Column(Modifier.weight(1f).then(if (first) Modifier else Modifier.ruleLeft().padding(start = 10.dp)).padding(vertical = 8.dp)) {
        Text(label, style = B.tm(12f, color = B.Ter))
        Text(value, style = B.tm(15f, FontWeight.SemiBold, if (accent) B.Cyan else B.Ink))
    }
}

@Composable
private fun Opening(b: Brief, speaker: BriefSpeaker) {
    val available by speaker.available.collectAsState()
    val speaking by speaker.speaking.collectAsState()
    val greeting = b.name?.let { "בוקר טוב, $it." } ?: "בוקר טוב."
    Column(Modifier.fillMaxWidth().ruleBottom().padding(top = 6.dp, bottom = 26.dp)) {
        Text(greeting, style = B.he(34f, FontWeight.Bold, lh = 1.15f, ls = -0.01f), modifier = Modifier.semantics { heading() })
        b.opening?.let { op ->
            Text(op, style = B.he(17f, color = B.Sec, lh = 1.7f), modifier = Modifier.padding(top = 12.dp))
            if (available != false) {
                val spoken = "$greeting $op"
                Row(
                    Modifier.padding(top = 16.dp).press({ speaker.toggle(spoken) }).heightIn(min = 44.dp)
                        .border(1.dp, B.Edge, B.Btn).padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Canvas(Modifier.width(11.dp).height(13.dp)) {
                        val sx = size.width / 14f; val sy = size.height / 16f
                        drawPath(Path().apply { moveTo(13 * sx, 8 * sy); lineTo(1 * sx, 15 * sy); lineTo(1 * sx, 1 * sy); close() }, B.Cyan)
                    }
                    Text(if (speaking) "משמיע" else "להאזין, ${BriefFormat.speakLength(spoken)}", style = B.he(14f))
                    Waveform(speaking)
                }
            }
        }
    }
}

private val WAVE = intArrayOf(4, 8, 12, 6, 13, 9, 5, 11, 13, 7, 10, 12, 6, 9)

/** 14 cyan bars; they move only while speaking (and never with reduced motion). */
@Composable
private fun Waveform(speaking: Boolean) {
    val reduced = LocalReducedMotion.current
    Row(Modifier.height(16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        if (speaking && !reduced) {
            val t = rememberInfiniteTransition(label = "wave")
            WAVE.forEachIndexed { i, h ->
                val s by t.animateFloat(
                    0.25f, 1f,
                    infiniteRepeatable(tween(700, easing = B.EaseInOut), RepeatMode.Reverse, StartOffset(i * 70)),
                    label = "w$i",
                )
                Box(Modifier.width(2.dp).height(h.dp).graphicsLayer { scaleY = s }.background(B.Cyan))
            }
        } else {
            val a = if (speaking) 1f else 0.35f
            WAVE.forEach { h -> Box(Modifier.width(2.dp).height(h.dp).background(B.Cyan.copy(alpha = a))) }
        }
    }
}

@Composable
private fun Index(entries: List<Triple<String, String, String>>, jump: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().ruleBottom().padding(vertical = 18.dp)) {
        Text("INDEX", style = B.tm(12f, FontWeight.SemiBold, B.Ter, ls = 0.2f))
        Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            entries.chunked(2).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    row.forEach { (no, title, key) ->
                        Row(
                            Modifier.weight(1f).press({ jump(key) }, role = Role.Button).heightIn(min = 44.dp),
                            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(no, style = B.tm(15f, color = B.Cyan))
                            Text(title, style = B.he(15f))
                        }
                    }
                    if (row.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
    }
}

// ---------------------------------------------------------------- sections

@Composable
private fun Section(content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().ruleBottom().padding(vertical = 28.dp), content = content)
}

@Composable
private fun LeadSection(no: String, lead: Lead, now: Instant, lockIn: Float) {
    val ctx = LocalContext.current
    Section {
        SectionHead(no, "הדבר האחד של היום", bottom = 14.dp, kicker = true)
        Column(
            Modifier.fillMaxWidth()
                .graphicsLayer { alpha = lockIn; val sc = 1.06f - 0.06f * lockIn; scaleX = sc; scaleY = sc }
                .cornerBrackets()
                .padding(horizontal = 18.dp, vertical = 20.dp),
        ) {
            Text(lead.title, style = B.he(28f, FontWeight.Bold, lh = 1.2f))
            BriefFormat.dueLine(lead.dueLabel, lead.dueIso, now)?.let {
                Text(it, style = B.tm(15f, FontWeight.SemiBold, B.Amber), modifier = Modifier.padding(top = 6.dp))
            }
            lead.progress?.let { p ->
                val f = p.done.toFloat() / p.total
                Box(
                    Modifier.padding(top = 14.dp).fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(B.Rule)
                        .semantics { progressBarRangeInfo = ProgressBarRangeInfo(p.done.toFloat(), 0f..p.total.toFloat()) },
                ) { Box(Modifier.fillMaxWidth(f).height(4.dp).background(B.Cyan)) }
                Text("${p.done} מתוך ${p.total} הושלמו", style = B.he(13f, color = B.Ter), modifier = Modifier.padding(top = 6.dp))
            }
            lead.context?.let { Text(it, style = B.he(16f, color = B.Sec, lh = 1.7f), modifier = Modifier.padding(top = 14.dp)) }
            lead.why?.let { why ->
                Text(
                    buildAnnotatedString { withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("למה זה חשוב: ") }; append(why) },
                    style = B.he(16f, lh = 1.7f), modifier = Modifier.padding(top = 8.dp),
                )
            }
            lead.action?.let { a -> FilledButton(a.label, { openLink(ctx, a.url) }, Modifier.padding(top = 16.dp)) }
        }
    }
}

@Composable
private fun SchoolRow(s: SchoolItem, now: Instant, shown: Boolean, onReveal: () -> Unit) {
    Row(Modifier.padding(top = 14.dp).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.Top) {
        Column(Modifier.weight(1f)) {
            Text(s.title, style = B.he(17f, FontWeight.Bold))
            s.detail?.let { Text(it, style = B.he(14f, color = B.Ter), modifier = Modifier.padding(top = 4.dp)) }
            BriefFormat.countdown(s.dueIso, now)?.let { Text(it, style = B.tm(14f, color = B.Ter), modifier = Modifier.padding(top = 4.dp)) }
        }
        s.grade?.let { g ->
            OutlineButton(
                onReveal, Modifier.widthIn(min = 76.dp).semantics { contentDescription = if (shown) "ציון $g" else "להציג ציון" },
            ) {
                Text(
                    if (shown) g.toString() else "להציג",
                    style = if (shown) B.tm(15f, FontWeight.SemiBold) else B.he(15f, FontWeight.Medium),
                    modifier = Modifier.padding(horizontal = 12.dp),
                )
            }
        }
    }
}

@Composable
private fun CheckRow(c: CheckItem, done: Boolean, onToggle: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().press(onToggle, role = Role.Checkbox).heightIn(min = 46.dp)
            .semantics { stateDescription = if (done) "בוצע" else "לא בוצע" },
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        val box = RoundedCornerShape(4.dp)
        Box(Modifier.size(18.dp).background(if (done) B.Cyan else B.Ground, box).border(1.5.dp, if (done) B.Cyan else B.Dash, box))
        Text(
            c.label,
            style = B.he(16f, color = if (done) B.Ter else B.Ink).copy(textDecoration = if (done) TextDecoration.LineThrough else null),
        )
    }
}

@Composable
private fun WorldRow(w: WorldItem, open: Boolean, onToggle: () -> Unit, onRead: () -> Unit) {
    val reduced = LocalReducedMotion.current
    val lift = with(LocalDensity.current) { 4.dp.roundToPx() }
    Column(Modifier.padding(top = 18.dp).fillMaxWidth()) {
        if (w.tag.isNotBlank()) Text(w.tag, style = B.tm(13f, color = B.Ter))
        Text(w.title, style = B.he(19f, FontWeight.Bold, lh = 1.35f), modifier = Modifier.padding(top = 2.dp))
        w.why?.let { why ->
            Text(
                buildAnnotatedString { withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = B.Ink)) { append("למה זה חשוב לך: ") }; append(why) },
                style = B.he(16f, color = B.Sec, lh = 1.65f), modifier = Modifier.padding(top = 6.dp),
            )
        }
        if (w.briefing != null || w.article != null) {
            val rot by animateFloatAsState(if (open) 180f else 0f, if (reduced) snap() else tween(200), label = "chev")
            Row(
                Modifier.padding(top = 4.dp).press(onToggle).heightIn(min = 44.dp).padding(horizontal = 2.dp)
                    .semantics { stateDescription = if (open) "פתוח" else "סגור" },
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(if (open) "סגור" else "קרא עוד על התחום", style = B.he(15f, FontWeight.Medium, B.Cyan))
                Canvas(Modifier.size(12.dp)) {
                    val u = size.width / 12f
                    rotate(rot) {
                        drawPath(
                            Path().apply { moveTo(2 * u, 4.5f * u); lineTo(6 * u, 8.5f * u); lineTo(10 * u, 4.5f * u) },
                            B.Cyan, style = Stroke(1.6f * u, cap = StrokeCap.Round),
                        )
                    }
                }
            }
            AnimatedVisibility(
                open,
                enter = if (reduced) EnterTransition.None else fadeIn(tween(320, easing = B.Ease)) + slideInVertically(tween(320, easing = B.Ease)) { -lift },
                exit = ExitTransition.None,
            ) { MoreBox(w, onRead) }
        }
    }
}

/** Level 1: the field briefing card. */
@Composable
private fun MoreBox(w: WorldItem, onRead: () -> Unit) {
    val br = w.briefing
    Column(
        Modifier.padding(top = 6.dp).fillMaxWidth().background(B.Panel, B.Card).border(1.dp, B.Rule, B.Card)
            .padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 14.dp),
    ) {
        br?.title?.let { Text(it, style = B.he(15f, FontWeight.Bold)) }
        br?.summary?.let { Text(it, style = B.he(16f, color = B.PanelInk, lh = 1.7f), modifier = Modifier.padding(top = 8.dp)) }
        if (br != null && br.points.isNotEmpty()) {
            Column(Modifier.padding(top = 10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                br.points.forEach { DashRow(it, B.he(15f, color = B.PanelInk, lh = 1.6f), dashTop = 11.dp) }
            }
        }
        br?.basis?.let {
            Text(it, style = B.he(13f, color = B.Ter), modifier = Modifier.padding(top = 12.dp).fillMaxWidth().ruleTop().padding(top = 10.dp))
        }
        w.article?.let { a ->
            Row(
                Modifier.padding(top = if (br == null) 0.dp else 14.dp).fillMaxWidth().press(onRead).heightIn(min = 48.dp)
                    .border(1.dp, B.Edge, B.Btn).padding(horizontal = 14.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text("להמשיך לקרוא את הכתבה המלאה", style = B.he(15f, FontWeight.Bold), modifier = Modifier.weight(1f, fill = false))
                a.minutes?.let { Text("$it MIN", style = B.tm(13f, FontWeight.Medium, B.Ter)) }
            }
        }
    }
}

/** Gauges for section 06, in spec order. Empty list hides the section. */
private fun bodyGauges(body: Body?, screenMinutes: Int?): List<@Composable () -> Unit> {
    val out = ArrayList<@Composable () -> Unit>()
    val sleep = body?.sleepMinutes
    if (sleep != null) {
        val target = body?.sleepTargetMinutes?.takeIf { it > 0 } ?: 480
        out.add { Gauge("שינה, מתוך יעד של ${BriefFormat.hoursPhrase(target)}", BriefFormat.hm(sleep), BriefFormat.fraction(sleep, target)) }
    }
    val battery = body?.bodyBattery
    if (battery != null) out.add { Gauge("Body Battery", battery.toString(), BriefFormat.fraction(battery, 100)) }
    if (screenMinutes != null) {
        val limit = body?.screenLimitMinutes?.takeIf { it > 0 }
        val label = if (limit != null) "זמן מסך אתמול, מתוך מגבלה של ${BriefFormat.hoursPhrase(limit)}" else "זמן מסך אתמול"
        out.add { Gauge(label, BriefFormat.hm(screenMinutes), BriefFormat.fraction(screenMinutes, limit)) }
    }
    return out
}

@Composable
private fun Footer(b: Brief, zone: ZoneId) {
    Column(Modifier.fillMaxWidth().padding(top = 28.dp)) {
        Text("סוף שידור. אם משהו כאן לא מדויק, תגיד לי ואתקן עד הגיליון הבא.", style = B.he(19f, FontWeight.Medium, lh = 1.5f))
        val next = b.nextIssueLabel?.let { "NEXT ISSUE $it" }
        val sync = BriefFormat.hhmm(b.schoolSyncedAt ?: b.generatedAt, zone)?.let { "SYNC $it" }
        if (next != null || sync != null) {
            Ltr {
                Row(Modifier.padding(top = 20.dp).fillMaxWidth().ruleTop().padding(top = 12.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(next.orEmpty(), style = B.tm(13f, color = B.Ter))
                    Text(sync.orEmpty(), style = B.tm(13f, color = B.Ter))
                }
            }
        }
        BriefFormat.hiddenLine(b.hidden)?.let { Text(it, style = B.he(13f, color = B.Ter, lh = 1.5f), modifier = Modifier.padding(top = 10.dp)) }
    }
}

// ---------------------------------------------------------------- empty and permission states

@Composable
private fun Wordmark() {
    Ltr {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("J.A.R.V.I.S", style = B.tm(26f, FontWeight.Bold, ls = 0.22f), modifier = Modifier.alignByBaseline())
            Text("DAILY BRIEF", style = B.tm(13f, FontWeight.Medium, B.Cyan), modifier = Modifier.alignByBaseline())
        }
    }
}

@Composable
private fun EmptyBrief(ui: BriefUi, onRetry: () -> Unit, onClose: () -> Unit) {
    Column(Modifier.fillMaxSize().systemBarsPadding().padding(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 44.dp)) {
        Wordmark()
        Box(Modifier.padding(top = 14.dp).fillMaxWidth().height(1.dp).background(B.Rule))
        val text = when {
            ui.loading -> "מביא את התדריך."
            ui.failed -> "לא הצלחתי להביא את התדריך. אנסה שוב כשתהיה רשת."
            else -> "עוד אין תדריך. המחשב בונה אותו כל לילה ב-01:30, והוא יופיע כאן כשיהיה מוכן."
        }
        Text(text, style = B.he(17f, color = B.Sec, lh = 1.7f), modifier = Modifier.padding(top = 20.dp))
        if (!ui.loading) {
            OutlineButton(onRetry, Modifier.padding(top = 20.dp)) {
                Text("לנסות שוב", style = B.he(14f), modifier = Modifier.padding(horizontal = 14.dp))
            }
        }
        TextLink("חזרה", onClose, Modifier.padding(top = 8.dp), size = 15f, weight = FontWeight.Medium, underline = false)
    }
}

/** Asked once, in Hebrew, before the first brief. Denied or skipped: the screen-time gauge stays hidden. */
@Composable
private fun UsageAsk(onAllow: () -> Unit, onSkip: () -> Unit) {
    Column(Modifier.fillMaxSize().systemBarsPadding().padding(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 44.dp)) {
        Wordmark()
        Box(Modifier.padding(top = 14.dp).fillMaxWidth().height(1.dp).background(B.Rule))
        Text("זמן מסך בתדריך", style = B.he(28f, FontWeight.Bold, lh = 1.2f), modifier = Modifier.padding(top = 28.dp).semantics { heading() })
        Text(
            "כדי להראות בבוקר כמה זמן מסך היה לך אתמול, אני צריך גישה לנתוני השימוש של אנדרואיד. " +
                "אני קורא רק את הסכום היומי, והוא נשאר בטלפון. אחרי שתאשר, חזור לכאן.",
            style = B.he(17f, color = B.Sec, lh = 1.7f), modifier = Modifier.padding(top = 12.dp),
        )
        FilledButton("לאשר גישה", onAllow, Modifier.padding(top = 24.dp))
        TextLink("לא עכשיו", onSkip, Modifier.padding(top = 8.dp), size = 15f, weight = FontWeight.Medium, underline = false)
    }
}
