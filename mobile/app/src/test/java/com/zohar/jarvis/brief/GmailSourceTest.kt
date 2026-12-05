package com.zohar.jarvis.brief

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.math.BigInteger
import java.time.ZonedDateTime
import java.util.Base64

class GmailSourceTest {
    private val tz = RefreshUtil.TZ
    private val now = ZonedDateTime.of(2026, 12, 5, 6, 30, 0, 0, tz)
    private val since = now.minusDays(3)
    private fun at(daysAgo: Long, h: Int) = now.minusDays(daysAgo).withHour(h).withMinute(10)
    private fun row(uid: String, thr: Long?, dt: ZonedDateTime, addr: String, name: String = "X", subject: String = "s", auto: Boolean = false) =
        GmailRow(uid, thr?.let { BigInteger.valueOf(it) }, false, dt, name, addr, subject, auto)

    @Test fun needsReplyRule() {
        val inbox = listOf(
            row("1", 100, at(2, 10), "dafna@biu.ac.il", "דפנה גד", "רישום לסמסטר"),
            row("2", 100, at(1, 16), "dafna@biu.ac.il", "דפנה גד", "Re: רישום לסמסטר"),  // newer in the same thread
            row("3", 101, at(1, 9), "elad@biu.ac.il"),                                      // I answered later
            row("4", 102, at(1, 8), "noga@gmail.com", "נגה", "ארוחה"),                     // my reply is older
            row("5", 103, at(1, 7), "news@site.com", auto = true),                          // List-Unsubscribe etc.
            row("6", 104, at(1, 7), "no-reply@site.com"),                                   // automated local part
            row("7", 105, at(1, 7), "zohar@gmail.com"),                                     // from me
            row("8", 106, now.minusDays(4), "old@biu.ac.il"),                               // outside the window
            row("9", null, at(0, 5), "x@y.com", "Y", "בלי שרשור"),                         // no thread id: keyed by uid
        )
        val sent = listOf(row("50", 101, at(1, 11), "zohar@gmail.com"), row("51", 102, at(2, 9), "zohar@gmail.com"))
        val picked = GmailSource.needsReply(inbox, sent, "Zohar@gmail.com", since)
        assertEquals(listOf("9", "2", "4"), picked.map { it.uid })
    }

    @Test fun repliesMirrorBuildReplies() {
        val r = GmailSource.replies(listOf(
            row("2", 0x1a2b, at(1, 16), "dafna@biu.ac.il", "דפנה גד", "Re: רישום / סמסטר"),
            row("9", null, at(0, 5), "x@y.com", "", "").copy(snippet = "רק גוף"),
        ), RefreshUtil.referenceTime(now.toLocalDate()))
        assertEquals("gmail:1a2b", r[0].getString("id"))
        assertEquals("דפנה גד", r[0].getString("from"))
        assertEquals("Re: רישום סמסטר", r[0].getString("summary"))       // clean() drops slashes
        assertEquals("אתמול ב-16:10", r[0].getString("when_label"))
        assertEquals("https://mail.google.com/mail/u/0/#all/1a2b", r[0].getJSONObject("action").getString("url"))
        assertEquals("gmail", r[0].getString("source"))
        assertEquals("gmail:uid9", r[1].getString("id"))
        assertEquals("x", r[1].getString("from"))                        // local part when there is no name
        assertEquals("רק גוף", r[1].getString("summary"))                // snippet when there is no subject
        assertEquals("היום ב-05:10", r[1].getString("when_label"))
    }

    @Test fun headersDecode() {
        assertEquals("דפנה גד", MailHeaders.decode("=?UTF-8?B?" + b64("דפנה גד") + "?="))
        assertEquals("שלום עולם", MailHeaders.decode("=?utf-8?Q?=D7=A9=D7=9C=D7=95=D7=9D?= =?utf-8?Q?_=D7=A2=D7=95=D7=9C=D7=9D?="))
        assertEquals("plain", MailHeaders.decode("plain"))
        assertEquals("Dafna, Gad" to "dafna@biu.ac.il", MailHeaders.parseAddr("\"Dafna, Gad\" <dafna@biu.ac.il>"))
        assertEquals("" to "a@b.c", MailHeaders.parseAddr("a@b.c"))
        val d = MailHeaders.parseDate("Thu, 4 Dec 2026 14:40:01 +0000 (UTC)", tz)!!
        assertEquals("2026-12-04T16:40+02:00", RefreshUtil.isoMinutes(d.withZoneSameInstant(tz)))
        assertEquals(null, MailHeaders.parseDate("not a date", tz))
        val h = MailHeaders.parse("From: a\r\n b <a@b.c>\r\nSubject: x\r\nSubject: y\r\n\r\n")
        assertEquals("a b <a@b.c>", h["from"])
        assertEquals("x", h["subject"])
    }

    @Test fun snippetPicksPlainAndCutsQuotes() {
        val plain = "שלום זהר,\nאפשר לאשר את הרישום?\n\nOn Wed, Dec 3, 2026 Zohar wrote:\n> old text\n"
        val raw = ("MIME-Version: 1.0\r\nContent-Type: multipart/alternative; boundary=\"bb\"\r\n\r\n" +
            "--bb\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n<p>html <b>version</b></p>\r\n" +
            "--bb\r\nContent-Type: text/plain; charset=UTF-8\r\nContent-Transfer-Encoding: base64\r\n\r\n" +
            Base64.getMimeEncoder().encodeToString(plain.toByteArray()) + "\r\n--bb--\r\n").toByteArray()
        assertEquals("שלום זהר, אפשר לאשר את הרישום?", MailSnippet.snippet(raw))
        val html = "Content-Type: text/html; charset=utf-8\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n<style>p{}</style><div>=D7=94=D7=99=D7=99 there</div>\r\n<div>-- </div>\r\nsignature"
        assertEquals("היי there", MailSnippet.snippet(html.toByteArray()))
        val withAttachment = ("Content-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nContent-Type: text/plain\r\nContent-Disposition: attachment; filename=a.txt\r\n\r\nattached\r\n" +
            "--x\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nbody text\r\n--x--").toByteArray()
        assertEquals("body text", MailSnippet.snippet(withAttachment))
    }

    @Test fun imapSessionIsReadOnlyAndParsesLiterals() {
        val fromHeader = "From: =?UTF-8?B?" + b64("דפנה גד") + "?= <dafna@biu.ac.il>\r\nSubject: =?UTF-8?B?" + b64("רישום") + "?=\r\nDate: Thu, 4 Dec 2026 14:40:00 +0000\r\n\r\n"
        val newsHeader = "From: News <news@site.com>\r\nSubject: Sale\r\nDate: Thu, 4 Dec 2026 10:00:00 +0200\r\nList-Unsubscribe: <mailto:u@site.com>\r\n\r\n"
        val sentHeader = "From: Zohar <zohar@gmail.com>\r\nSubject: Re: x\r\nDate: Wed, 3 Dec 2026 09:00:00 +0200\r\n\r\n"
        val body = "Content-Type: text/plain; charset=utf-8\r\n\r\nאפשר לאשר?\r\n"
        val s = Script()
        s.line("* OK Gimap ready")
        s.line("J001 OK LOGIN completed")
        s.line("* 3 EXISTS"); s.line("J002 OK [READ-ONLY] INBOX selected")
        s.line("* SEARCH 11 12"); s.line("J003 OK SEARCH completed")
        s.lit("* 1 FETCH (X-GM-THRID 1789 UID 11 FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED)]", fromHeader, ")")
        s.lit("* 2 FETCH (X-GM-THRID 1790 UID 12 FLAGS () BODY[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED)]", newsHeader, ")")
        s.line("J004 OK Success")
        s.line("* LIST (\\HasNoChildren) \"/\" \"INBOX\""); s.line("* LIST (\\All \\HasNoChildren) \"/\" \"[Gmail]/All Mail\"")
        s.line("* LIST (\\HasNoChildren \\Sent) \"/\" \"[Gmail]/Sent Mail\""); s.line("J005 OK Success")
        s.line("J006 OK [READ-ONLY] Sent selected")
        s.line("* SEARCH 50"); s.line("J007 OK SEARCH completed")
        s.lit("* 1 FETCH (X-GM-THRID 1789 UID 50 FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED)]", sentHeader, ")")
        s.line("J008 OK Success")
        s.line("J009 OK [READ-ONLY] INBOX selected")
        s.lit("* 1 FETCH (UID 11 BODY[]<0>", body, ")"); s.line("J010 OK Success")
        s.line("* BYE LOGOUT Requested"); s.line("J011 OK 73 good day")
        val out = ByteArrayOutputStream()
        val rows = GmailSource.collect(ByteArrayInputStream(s.bytes()) to out, "zohar@gmail.com", "app pass\"x", now)
        assertEquals(1, rows.size)
        val r = rows[0]
        assertEquals("11", r.uid); assertEquals(BigInteger.valueOf(1789), r.thrid); assertTrue(r.seen)
        assertEquals("דפנה גד", r.name); assertEquals("dafna@biu.ac.il", r.addr); assertEquals("רישום", r.subject)
        assertEquals("אפשר לאשר?", r.snippet)
        val sent = String(out.toByteArray())
        assertTrue(sent.contains("J001 LOGIN \"zohar@gmail.com\" \"app pass\\\"x\"\r\n"))
        assertTrue(sent.contains("J003 UID SEARCH SINCE 02-Dec-2026\r\n"))
        assertTrue(sent.contains("J006 EXAMINE \"[Gmail]/Sent Mail\"\r\n"))
        assertTrue(sent.contains("J010 UID FETCH 11 (BODY.PEEK[]<0.30000>)\r\n"))
        assertFalse(sent.contains("SELECT") || sent.contains("STORE") || sent.contains("BODY["))  // EXAMINE + BODY.PEEK only
    }

    @Test fun loginFailureIsAShortMessage() {
        val s = Script(); s.line("* OK ready"); s.line("J001 NO [AUTHENTICATIONFAILED] Invalid credentials (Failure)")
        try {
            GmailSource.collect(ByteArrayInputStream(s.bytes()) to ByteArrayOutputStream(), "a@b.c", "pw", now)
            throw AssertionError("expected failure")
        } catch (e: RefreshError) {
            assertEquals("Gmail rejected the address or app password", RefreshUtil.describe(e))
        }
    }

    private fun b64(s: String) = Base64.getEncoder().encodeToString(s.toByteArray())

    private class Script {
        private val b = ByteArrayOutputStream()
        fun line(s: String) { b.write((s + "\r\n").toByteArray()) }
        fun lit(head: String, literal: String, tail: String) {
            val bytes = literal.toByteArray()
            b.write("$head {${bytes.size}}\r\n".toByteArray()); b.write(bytes); b.write("$tail\r\n".toByteArray())
        }
        fun bytes(): ByteArray = b.toByteArray()
    }
}
