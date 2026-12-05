package com.zohar.jarvis.brief

import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.math.BigInteger
import java.nio.charset.Charset
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.util.Base64
import java.util.Locale
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/*
 * Gmail "needs reply", port of core/connectors/gmail.py over a tiny read-only IMAP client (imap.gmail.com:993).
 *
 * Why not Jakarta Mail: the android-mail artifact (+ activation) adds ~1 MB and a MIME stack we barely use, and the
 * rule needs Gmail's X-GM-THRID, which Jakarta Mail only exposes through the separate gimap provider or raw
 * protocol commands. The rule needs eight IMAP commands (LOGIN, LIST, EXAMINE, UID SEARCH, UID FETCH, LOGOUT), so a
 * ~150-line client over SSLSocket is lighter, has no new dependency, and is fully JVM-testable. Mailboxes are only
 * opened with EXAMINE and bodies fetched with BODY.PEEK: nothing is ever marked read or changed.
 */

data class GmailRow(
    val uid: String?, val thrid: BigInteger?, val seen: Boolean, val dt: ZonedDateTime,
    val name: String, val addr: String, val subject: String, val auto: Boolean, val snippet: String = "",
)

/** RFC 5322 header helpers (what email.policy.default + gmail._dec do for us in Python). */
object MailHeaders {
    private val ENC_WORD = Regex("""=\?([^?\s]+)\?([BbQq])\?([^?\s]*)\?=""")
    private val BETWEEN_WORDS = Regex("""(\?=)\s+(=\?)""")

    /** Header block -> lowercase name to unfolded value (first occurrence wins, like Message.get). */
    fun parse(block: String): Map<String, String> {
        val out = LinkedHashMap<String, String>()
        var name: String? = null; val value = StringBuilder()
        fun flush() { name?.let { n -> if (n !in out) out[n] = value.toString().trim() }; name = null; value.clear() }
        for (line in block.split("\r\n", "\n")) {
            if (line.isEmpty()) { flush(); break }
            if ((line[0] == ' ' || line[0] == '\t') && name != null) { value.append(line); continue }
            flush()
            val c = line.indexOf(':')
            if (c > 0) { name = line.substring(0, c).trim().lowercase(Locale.ROOT); value.append(line.substring(c + 1)) }
        }
        flush()
        return out
    }

    fun charset(name: String?): Charset = try { Charset.forName(name?.trim()?.trim('"') ?: "UTF-8") } catch (e: Exception) { Charsets.UTF_8 }

    /** RFC 2047 encoded words; whitespace between adjacent encoded words is dropped. */
    fun decode(v: String?): String {
        var s = v ?: return ""
        while (BETWEEN_WORDS.containsMatchIn(s)) s = BETWEEN_WORDS.replace(s, "$1$2")
        return ENC_WORD.replace(s) { m ->
            val cs = charset(m.groupValues[1].substringBefore('*'))
            try {
                val bytes = if (m.groupValues[2].equals("B", true)) Base64.getMimeDecoder().decode(m.groupValues[3])
                else qp(m.groupValues[3].replace('_', ' '), header = true)
                String(bytes, cs)
            } catch (e: Exception) { m.value }
        }.trim()
    }

    fun qp(s: String, header: Boolean = false): ByteArray {
        val out = ByteArrayOutputStream()
        var i = 0
        val b = s.toByteArray(Charsets.ISO_8859_1)
        while (i < b.size) {
            val c = b[i].toInt() and 0xff
            if (c == '='.code) {
                if (!header && i + 1 < b.size && (b[i + 1] == '\r'.code.toByte() || b[i + 1] == '\n'.code.toByte())) {
                    i += if (i + 2 < b.size && b[i + 1] == '\r'.code.toByte() && b[i + 2] == '\n'.code.toByte()) 3 else 2
                    continue
                }
                val hex = if (i + 2 < b.size) String(b, i + 1, 2, Charsets.ISO_8859_1) else ""
                val v = hex.toIntOrNull(16)
                if (v != null) { out.write(v); i += 3; continue }
            }
            out.write(c); i++
        }
        return out.toByteArray()
    }

    /** email.utils.parseaddr: ("Display Name", "addr@host"). */
    fun parseAddr(v: String): Pair<String, String> {
        val s = v.trim()
        val lt = s.lastIndexOf('<'); val gt = s.lastIndexOf('>')
        if (lt >= 0 && gt > lt) {
            val name = s.substring(0, lt).trim().removeSurrounding("\"").replace("\\\"", "\"").trim()
            return name to s.substring(lt + 1, gt).trim()
        }
        val paren = Regex("""^(\S+@\S+)\s*\((.*)\)$""").find(s)
        if (paren != null) return paren.groupValues[2].trim() to paren.groupValues[1]
        return "" to s.removeSurrounding("\"")
    }

    private val MONTHS = listOf("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    private val ZONES = mapOf("UT" to 0, "GMT" to 0, "Z" to 0, "EST" to -5, "EDT" to -4, "CST" to -6, "CDT" to -5,
        "MST" to -7, "MDT" to -6, "PST" to -8, "PDT" to -7)
    private val DATE_RE = Regex("""(?i)(\d{1,2})\s+([a-z]{3})[a-z]*\s+(\d{2,4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([+-]\d{4}|[a-z]+)?""")

    /** email.utils.parsedate_to_datetime, tolerant; no zone or "-0000" is taken as [fallback]. Null when unparseable. */
    fun parseDate(v: String?, fallback: ZoneId): ZonedDateTime? {
        val s = (v ?: return null).replace(Regex("""\([^)]*\)"""), " ")
        val m = DATE_RE.find(s) ?: return null
        return try {
            val mon = MONTHS.indexOf(m.groupValues[2].lowercase(Locale.ROOT)).takeIf { it >= 0 } ?: return null
            var y = m.groupValues[3].toInt()
            if (m.groupValues[3].length <= 2) y += if (y > 68) 1900 else 2000
            val ldt = LocalDateTime.of(y, mon + 1, m.groupValues[1].toInt(), m.groupValues[4].toInt(), m.groupValues[5].toInt(),
                m.groupValues[6].toIntOrNull() ?: 0)
            val z = m.groupValues[7]
            val zone: ZoneId = when {
                z.isEmpty() || z == "-0000" -> fallback
                z[0] == '+' || z[0] == '-' -> {
                    val sign = if (z[0] == '-') -1 else 1
                    ZoneOffset.ofTotalSeconds(sign * (z.substring(1, 3).toInt() * 3600 + z.substring(3, 5).toInt() * 60))
                }
                else -> ZONES[z.uppercase(Locale.ROOT)]?.let { ZoneOffset.ofHours(it) } ?: fallback
            }
            ldt.atZone(zone)
        } catch (e: Exception) { null }
    }
}

/** gmail._snippet: best text body (plain before html), quotes and signatures cut, 160 characters. */
object MailSnippet {
    private val QUOTE_START = Regex("""^(on .+ wrote:|ב-?.+ כתב|-----original|from:|שלח:)""", RegexOption.IGNORE_CASE)
    private val STYLE = Regex("""<(style|script).*?</\1>""", setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL))
    private val TAG = Regex("""<[^>]+>""")

    class Part(val headers: Map<String, String>, val body: ByteArray) {
        val type: String get() = (headers["content-type"]?.substringBefore(';')?.trim()?.lowercase(Locale.ROOT)).takeIf { !it.isNullOrEmpty() && it.contains('/') } ?: "text/plain"
        fun param(name: String): String? = Regex("""(?i)(?:^|;)\s*$name\s*=\s*("([^"]*)"|[^;\s]+)""").find(headers["content-type"].orEmpty())
            ?.let { it.groupValues[2].ifEmpty { it.groupValues[1] } }
        val isAttachment: Boolean get() = headers["content-disposition"]?.substringBefore(';')?.trim()?.equals("attachment", true) == true
    }

    private fun indexOf(h: ByteArray, n: ByteArray, from: Int = 0): Int {
        outer@ for (i in from..h.size - n.size) { for (j in n.indices) if (h[i + j] != n[j]) continue@outer; return i }
        return -1
    }

    fun parse(raw: ByteArray): Part {
        var sep = indexOf(raw, "\r\n\r\n".toByteArray()); var skip = 4
        val lf = indexOf(raw, "\n\n".toByteArray())
        if (sep < 0 || (lf in 0 until sep)) { sep = lf; skip = 2 }
        if (sep < 0) return Part(MailHeaders.parse(String(raw, Charsets.UTF_8)), ByteArray(0))
        return Part(MailHeaders.parse(String(raw, 0, sep, Charsets.UTF_8)), raw.copyOfRange(sep + skip, raw.size))
    }

    fun subparts(p: Part): List<Part> {
        val boundary = p.param("boundary") ?: return emptyList()
        val text = String(p.body, Charsets.ISO_8859_1)
        val delim = "--$boundary"
        val out = ArrayList<Part>()
        val chunks = text.split(delim)
        for (c in chunks.drop(1)) {
            if (c.startsWith("--")) break
            val body = c.removePrefix("\r\n").removePrefix("\n").removeSuffix("\r\n").removeSuffix("\n")
            out += parse(body.toByteArray(Charsets.ISO_8859_1))
        }
        return out
    }

    /** EmailMessage._find_body + get_body(("plain", "html")). */
    fun findBody(top: Part): Part? {
        val prefs = listOf("plain", "html")
        var best: Part? = null; var bestPrio = prefs.size
        fun walk(p: Part): Boolean {
            if (p.isAttachment) return false
            val (main, sub) = p.type.split('/', limit = 2).let { it[0] to it.getOrElse(1) { "" } }
            if (main == "text") {
                val prio = prefs.indexOf(sub)
                if (prio in 0 until bestPrio) { bestPrio = prio; best = p; if (prio == 0) return true }
                return false
            }
            if (main != "multipart") return false
            val parts = subparts(p)
            if (sub != "related") { for (s in parts) if (walk(s)) return true; return false }
            val start = p.param("start")
            val cand = parts.firstOrNull { start != null && it.headers["content-id"] == start } ?: parts.firstOrNull()
            return cand != null && walk(cand)
        }
        walk(top)
        return best
    }

    fun content(p: Part): String {
        val cte = p.headers["content-transfer-encoding"]?.trim()?.lowercase(Locale.ROOT)
        val bytes = when (cte) {
            "base64" -> try {
                val clean = String(p.body, Charsets.ISO_8859_1).filter { it.isLetterOrDigit() || it == '+' || it == '/' }
                Base64.getDecoder().decode(clean.substring(0, clean.length - clean.length % 4))
            } catch (e: Exception) { ByteArray(0) }
            "quoted-printable" -> MailHeaders.qp(String(p.body, Charsets.ISO_8859_1))
            else -> p.body
        }
        return String(bytes, MailHeaders.charset(p.param("charset")))
    }

    fun snippet(raw: ByteArray): String {
        var text = try {
            val body = findBody(parse(raw))
            if (body == null) "" else {
                var t = content(body)
                if (body.type == "text/html") t = TAG.replace(STYLE.replace(t, " "), " ")
                t
            }
        } catch (e: Exception) { "" }
        val lines = ArrayList<String>()
        for (l in text.lines()) {
            val ln = l.trim()
            if (QUOTE_START.containsMatchIn(ln) || ln.startsWith(">") || ln == "--") break
            if (ln.isNotEmpty()) lines += ln
        }
        text = lines.joinToString(" ")
        return RefreshUtil.clip(text, 160)
    }
}

/** Just enough IMAP4rev1 for the rule. Responses are read as (text, literals) per untagged line. */
class ImapSession(input: InputStream, private val out: OutputStream) {
    data class Untagged(val text: String, val literals: List<ByteArray>)
    data class Reply(val status: String, val untagged: List<Untagged>)

    private val inp = BufferedInputStream(input)
    private var tag = 0

    private fun readLine(): String {
        val b = ByteArrayOutputStream()
        while (true) {
            val c = inp.read()
            if (c < 0) throw IOException("connection closed")
            if (c == '\n'.code) break
            b.write(c)
        }
        val a = b.toByteArray()
        val n = if (a.isNotEmpty() && a.last() == '\r'.code.toByte()) a.size - 1 else a.size
        return String(a, 0, n, Charsets.UTF_8)
    }

    private fun readLiteral(n: Int): ByteArray {
        val a = ByteArray(n); var off = 0
        while (off < n) { val r = inp.read(a, off, n - off); if (r < 0) throw IOException("connection closed"); off += r }
        return a
    }

    private val LIT = Regex("""\{(\d+)\}$""")

    /** One full response (a line plus any literals it announces and the text that follows them). */
    private fun readResponse(): Untagged {
        val text = StringBuilder(); val lits = ArrayList<ByteArray>()
        var line = readLine()
        while (true) {
            val m = LIT.find(line)
            if (m == null) { text.append(line); break }
            text.append(line, 0, m.range.first)
            lits += readLiteral(m.groupValues[1].toInt())
            line = readLine()
        }
        return Untagged(text.toString(), lits)
    }

    fun greeting() {
        val g = readResponse().text
        if (!g.startsWith("* OK") && !g.startsWith("* PREAUTH")) throw IOException("bad greeting")
    }

    fun command(cmd: String): Reply {
        val t = "J" + (++tag).toString().padStart(3, '0')
        out.write("$t $cmd\r\n".toByteArray(Charsets.UTF_8)); out.flush()
        val un = ArrayList<Untagged>()
        while (true) {
            val r = readResponse()
            if (r.text.startsWith("$t ")) return Reply(r.text.substring(t.length + 1).substringBefore(' ').uppercase(Locale.ROOT), un)
            if (r.text.startsWith("* ")) un += r
        }
    }

    companion object {
        fun quote(s: String): String = "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
    }
}

object GmailSource {
    const val HOST = "imap.gmail.com"
    const val PORT = 993
    const val WINDOW_DAYS = 3L
    private const val MAX_ITEMS = 8
    private val MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    private const val HDRS = "FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED"
    private val AUTO_LOCAL = Regex("(no-?reply|do-?not-?reply|mailer-daemon|notifications?|bounce|newsletter)", RegexOption.IGNORE_CASE)

    fun imapDate(d: ZonedDateTime) = "%02d-%s-%d".format(d.dayOfMonth, MONTHS[d.monthValue - 1], d.year)

    fun threadUrl(thrid: BigInteger) = "https://mail.google.com/mail/u/0/#all/${thrid.toString(16)}"

    /** Header literal + FETCH metadata -> row (null without a parseable Date, as in the PC connector). */
    fun row(meta: String, headerBlock: ByteArray, zone: ZoneId): GmailRow? {
        val h = MailHeaders.parse(String(headerBlock, Charsets.UTF_8))
        val dt = MailHeaders.parseDate(h["date"], zone)?.withZoneSameInstant(zone) ?: return null
        val (name, addr) = MailHeaders.parseAddr(MailHeaders.decode(h["from"]))
        val auto = !h["list-unsubscribe"].isNullOrEmpty() ||
            (h["precedence"] ?: "").lowercase(Locale.ROOT) in setOf("bulk", "list", "junk") ||
            (h["auto-submitted"] ?: "no").lowercase(Locale.ROOT) != "no"
        return GmailRow(
            uid = Regex("""UID (\d+)""").find(meta)?.groupValues?.get(1),
            thrid = Regex("""X-GM-THRID (\d+)""").find(meta)?.groupValues?.get(1)?.let { BigInteger(it) },
            seen = meta.contains("\\Seen"), dt = dt, name = name, addr = addr.lowercase(Locale.ROOT),
            subject = MailHeaders.decode(h["subject"]), auto = auto,
        )
    }

    /**
     * The needs-reply rule (gmail.GmailConnector._collect): inbox mail in the window, not from me, not automated
     * (headers or a noreply-like local part), and no later message of mine in the same thread; newest per thread,
     * newest first, at most 8.
     */
    fun needsReply(inbox: List<GmailRow>, sent: List<GmailRow>, me: String, since: ZonedDateTime): List<GmailRow> {
        val replied = HashMap<BigInteger, ZonedDateTime>()
        for (r in sent) {
            val t = r.thrid ?: continue
            val prev = replied[t]
            if (prev == null || r.dt.isAfter(prev)) replied[t] = r.dt
        }
        val meLow = me.lowercase(Locale.ROOT)
        val cand = inbox.filter { r ->
            !r.dt.isBefore(since) && r.addr != meLow && !r.auto && !AUTO_LOCAL.containsMatchIn(r.addr.substringBefore('@')) &&
                !(r.thrid != null && replied[r.thrid]?.let { !it.isBefore(r.dt) } == true)
        }
        val best = LinkedHashMap<Any?, GmailRow>()
        for (r in cand) {
            val k: Any? = r.thrid ?: r.uid
            val cur = best[k]
            if (cur == null || r.dt.isAfter(cur.dt)) best[k] = r
        }
        return best.values.sortedByDescending { it.dt.toInstant() }.take(MAX_ITEMS)
    }

    /** GmailConnector.needs_reply() rows + compiler.build_replies -> replies[] items (max 5). */
    fun replies(rows: List<GmailRow>, now: ZonedDateTime): List<JSONObject> {
        val out = ArrayList<JSONObject>()
        for (r in rows) {
            val rid = if (r.thrid != null) r.thrid.toString(16) else "uid${r.uid}"
            val from = RefreshUtil.clip(r.name.ifEmpty { r.addr.substringBefore('@') }, 60)
            val sender = RefreshUtil.clean(Regex("<[^>]*>").replace(from, "").trim(' ', '"').ifEmpty { from }, 60)
            val subject = RefreshUtil.clip(r.subject, 100)
            val summary = RefreshUtil.clean(subject.ifEmpty { r.snippet }, 140)
            if (summary.isEmpty()) continue
            val received = RefreshUtil.parseIso(RefreshUtil.isoMinutes(r.dt), now.zone)
            val url = if (r.thrid != null) threadUrl(r.thrid) else "https://mail.google.com/mail/u/0/#inbox"
            out += JSONObject().put("id", "gmail:$rid").put("from", sender.ifEmpty { "לא ידוע" }).put("summary", summary)
                .put("when_label", whenLabel(received, now) ?: JSONObject.NULL).put("source", "gmail")
                .put("action", JSONObject().put("label", "לענות במייל").put("url", url))
        }
        return out.take(5)
    }

    /** compiler.when_label */
    fun whenLabel(d: ZonedDateTime?, now: ZonedDateTime): String? {
        d ?: return null
        val local = d.withZoneSameInstant(now.zone)
        val days = java.time.temporal.ChronoUnit.DAYS.between(local.toLocalDate(), now.toLocalDate())
        val t = RefreshUtil.hhmm(local)
        return when {
            days <= 0 -> "היום ב-$t"
            days == 1L -> "אתמול ב-$t"
            else -> "לפני $days ימים"
        }
    }

    private fun sentFolder(s: ImapSession): String? {
        val r = s.command("LIST \"\" \"*\"")
        for (u in r.untagged) {
            if (!u.text.contains("\\Sent")) continue
            val t = u.text + (u.literals.firstOrNull()?.let { "\"" + String(it, Charsets.UTF_8) + "\"" } ?: "")
            val m = Regex(""""([^"]+)"\s*$""").find(t) ?: Regex("""(\S+)\s*$""").find(t)
            return m?.groupValues?.get(1)
        }
        return null
    }

    private fun fetchHeaders(s: ImapSession, folder: String, since: ZonedDateTime, zone: ZoneId): List<GmailRow> {
        val name = if (folder.contains(' ') || folder.contains('[')) "\"$folder\"" else folder
        if (s.command("EXAMINE $name").status != "OK") return emptyList()
        val sr = s.command("UID SEARCH SINCE ${imapDate(since)}")
        if (sr.status != "OK") return emptyList()
        val uids = sr.untagged.firstOrNull { it.text.startsWith("* SEARCH") }?.text?.removePrefix("* SEARCH")?.trim()
            ?.split(Regex("\\s+"))?.filter { it.isNotEmpty() }.orEmpty().takeLast(80)
        val rows = ArrayList<GmailRow>()
        for (batch in uids.chunked(40)) {
            val r = s.command("UID FETCH ${batch.joinToString(",")} (X-GM-THRID FLAGS BODY.PEEK[HEADER.FIELDS ($HDRS)])")
            if (r.status != "OK") continue
            for (u in r.untagged) {
                if (!u.text.contains("FETCH") || u.literals.isEmpty()) continue
                row(u.text, u.literals[0], zone)?.let { rows += it }
            }
        }
        return rows
    }

    /** Runs the whole read-only session on [io] (already connected). [now] is the real clock. */
    fun collect(io: Pair<InputStream, OutputStream>, addr: String, pw: String, now: ZonedDateTime): List<GmailRow> {
        val s = ImapSession(io.first, io.second)
        s.greeting()
        val login = s.command("LOGIN ${ImapSession.quote(addr)} ${ImapSession.quote(pw)}")
        if (login.status != "OK") throw RefreshError("Gmail rejected the address or app password")
        try {
            val since = now.minusDays(WINDOW_DAYS)
            val inbox = fetchHeaders(s, "INBOX", since, now.zone)
            val sent = sentFolder(s)?.let { fetchHeaders(s, it, since, now.zone) }.orEmpty()
            val picked = needsReply(inbox, sent, addr, since)
            s.command("EXAMINE INBOX")
            return picked.map { r ->
                val f = r.uid?.let { s.command("UID FETCH $it (BODY.PEEK[]<0.30000>)") }
                val lit = f?.takeIf { it.status == "OK" }?.untagged?.firstOrNull { it.literals.isNotEmpty() }?.literals?.get(0)
                r.copy(snippet = lit?.let { MailSnippet.snippet(it) } ?: "")
            }
        } finally {
            try { s.command("LOGOUT") } catch (e: Exception) { /* closing anyway */ }
        }
    }

    /** TLS to imap.gmail.com:993 with hostname verification (SSLSocket does not verify it by default). */
    fun fetch(creds: GmailCreds, now: ZonedDateTime, refNow: ZonedDateTime): List<JSONObject> {
        val sock = SSLSocketFactory.getDefault().createSocket(HOST, PORT) as SSLSocket
        try {
            sock.soTimeout = 25_000
            sock.sslParameters = sock.sslParameters.also { it.endpointIdentificationAlgorithm = "HTTPS" }
            sock.startHandshake()
            val rows = collect(sock.inputStream to sock.outputStream, creds.address, creds.appPassword, now)
            return replies(rows, refNow)
        } finally {
            try { sock.close() } catch (e: Exception) { /* ignore */ }
        }
    }
}
