"""Gmail connector (private): unanswered mail from the last 3 days that probably needs a reply. READ-ONLY.

Auth route: Google Calendar here uses a secret iCal URL (no OAuth), so there is no Google OAuth flow to extend.
Cheapest secure route: a Google App Password over IMAP (imap.gmail.com:993, SSL). The mailbox is opened with
EXAMINE (read-only) and bodies are fetched with BODY.PEEK, so nothing is ever marked read or changed.
Setup: Google account needs 2-Step Verification; create an app password at myaccount.google.com/apppasswords,
paste the address + the 16-character code in the login form. Both are kept ONLY in the OS keyring
(GMAIL_ADDRESS, GMAIL_APP_PASSWORD). Nothing is written to disk or logs; mail contents are never logged.

snapshot() keys:
  needs_reply  [{"id": "gmail:<thread hex>", "from": display name, "subject", "snippet" (<=160 chars, quotes and
                 signatures stripped), "received_iso", "unread": bool, "url": web link to the thread}]
                 newest first, max 8. A message qualifies when it is in the inbox, arrived in the last 3 days,
                 is not from the user, is not automated (noreply / list / bulk / auto-submitted headers), and
                 the user has sent nothing later in the same thread.
  window_days  3
  error        only on failure
"""
from __future__ import annotations

import asyncio
import email
import email.policy
import email.utils
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from typing import Any

from core.connectors import _util as U
from core.connectors.base import Connector, SecretSpec, register
from core.security.secrets import get_secret, set_secret
from core.tools.registry import Tier, tool

HOST, PORT = "imap.gmail.com", 993
ADDR_KEY, PASS_KEY = "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"
WINDOW_DAYS = 3
MAX_ITEMS = 8
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_HDRS = "FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED"
_AUTO_LOCAL = re.compile(r"(no-?reply|do-?not-?reply|mailer-daemon|notifications?|bounce|newsletter)", re.I)
_QUOTE_START = re.compile(r"^(on .+ wrote:|ב-?.+ כתב|-----original|from:|שלח:)", re.I)


def _connect(addr: str, pw: str) -> Any:
    """Tests monkeypatch this. Returns a logged-in imaplib.IMAP4_SSL."""
    m = imaplib.IMAP4_SSL(HOST, PORT, timeout=25)
    m.login(addr, pw)
    return m


def _login_error(e: Exception) -> U.ConnectorError:
    t = str(e).lower()
    if "application-specific" in t or "app password" in t:
        return U.ConnectorError("Gmail needs an app password (turn on 2-Step Verification, then create one)")
    if "authenticationfailed" in t or "invalid credentials" in t or "auth" in t:
        return U.ConnectorError("Gmail rejected the address or app password")
    return U.ConnectorError("Gmail IMAP login failed")


def _imap_date(d: datetime) -> str:
    return f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}"


def _dec(v: Any) -> str:
    try:
        return str(make_header(decode_header(str(v or "")))).strip()
    except Exception:  # noqa: BLE001
        return str(v or "").strip()


def _items(data: list[Any]) -> list[tuple[bytes, bytes]]:
    """imaplib FETCH reply -> [(metadata line incl. trailing parts, literal)]."""
    out: list[list[bytes]] = []
    for part in data or []:
        if isinstance(part, tuple):
            out.append([part[0], part[1]])
        elif isinstance(part, (bytes, bytearray)) and out:
            out[-1][0] += bytes(part)
    return [(a, b) for a, b in out]


def _meta(meta: bytes) -> dict[str, Any]:
    t = meta.decode("ascii", "replace")
    m_uid, m_th = re.search(r"UID (\d+)", t), re.search(r"X-GM-THRID (\d+)", t)
    return {"uid": m_uid.group(1) if m_uid else None, "thrid": int(m_th.group(1)) if m_th else None,
            "seen": "\\Seen" in t}


def _snippet(raw: bytes) -> str:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    text = ""
    try:
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        if body is not None and body.get_content_type() == "text/html":
            text = re.sub(r"<(style|script).*?</\1>", " ", text, flags=re.S | re.I)
            text = re.sub(r"<[^>]+>", " ", text)
    except Exception:  # noqa: BLE001
        text = ""
    lines = []
    for ln in str(text).splitlines():
        ln = ln.strip()
        if _QUOTE_START.match(ln) or ln.startswith(">") or ln == "--":
            break
        if ln:
            lines.append(ln)
    return U.clip(" ".join(lines), 160)


def _thread_url(thrid: int) -> str:
    return f"https://mail.google.com/mail/u/0/#all/{thrid:x}"


class GmailConnector(Connector):
    id = "gmail"
    name = "Gmail"
    private = True
    refresh_minutes = 30
    secrets = [SecretSpec(
        name=ADDR_KEY,
        label="Gmail address + app password (Google account -> Security -> 2-Step Verification -> App passwords). "
              "Read-only use; stored only in the OS keyring.",
        help_url="https://myaccount.google.com/apppasswords", kind="login")]
    login_fields = [{"name": "username", "label": "Gmail address"},
                    {"name": "password", "label": "App password (16 characters)", "secret": True}]

    async def login(self, **fields: Any) -> None:
        addr = str(fields.get("username") or fields.get("email") or "").strip()
        pw = re.sub(r"\s+", "", str(fields.get("password") or ""))
        if not addr or not pw:
            raise U.ConnectorError("address and app password are required")

        def check() -> None:
            try:
                m = _connect(addr, pw)
            except imaplib.IMAP4.error as e:
                raise _login_error(e) from None
            except OSError:
                raise U.ConnectorError("Could not reach Gmail (network error)") from None
            try:
                m.logout()
            except Exception:  # noqa: BLE001
                pass

        await asyncio.to_thread(check)
        set_secret(ADDR_KEY, addr)
        set_secret(PASS_KEY, pw)

    def _creds(self) -> tuple[str, str]:
        a, p = get_secret(ADDR_KEY), get_secret(PASS_KEY)
        if not (a and p):
            raise U.ConnectorError("Gmail not set up - enter address + app password in setup")
        return a, p

    # ---------------------------------------------------------------- sync IMAP work
    @staticmethod
    def _sent_folder(m: Any) -> str | None:
        typ, data = m.list()
        for ln in data or []:
            s = ln.decode("utf-8", "replace") if isinstance(ln, (bytes, bytearray)) else str(ln)
            if "\\Sent" in s:
                mm = re.search(r'"([^"]+)"\s*$', s) or re.search(r"(\S+)\s*$", s)
                return mm.group(1) if mm else None
        return None

    def _fetch_headers(self, m: Any, folder: str, since: datetime) -> list[dict[str, Any]]:
        typ, _ = m.select(f'"{folder}"' if " " in folder or "[" in folder else folder, readonly=True)
        if typ != "OK":
            return []
        typ, data = m.uid("SEARCH", None, "SINCE", _imap_date(since))
        uids = data[0].split() if typ == "OK" and data and data[0] else []
        rows: list[dict[str, Any]] = []
        for i in range(0, len(uids[-80:]), 40):
            batch = b",".join(uids[-80:][i:i + 40]).decode()
            typ, data = m.uid("FETCH", batch, f"(X-GM-THRID FLAGS BODY.PEEK[HEADER.FIELDS ({_HDRS})])")
            if typ != "OK":
                continue
            for meta, lit in _items(data):
                h = email.message_from_bytes(lit, policy=email.policy.default)
                try:
                    dt = email.utils.parsedate_to_datetime(str(h.get("Date")))
                    dt = (dt if dt.tzinfo else dt.replace(tzinfo=U.TZ)).astimezone(U.TZ)
                except Exception:  # noqa: BLE001
                    continue
                name, addr = email.utils.parseaddr(_dec(h.get("From")))
                rows.append({**_meta(meta), "dt": dt, "name": name, "addr": addr.lower(),
                             "subject": _dec(h.get("Subject")),
                             "auto": bool(h.get("List-Unsubscribe")) or str(h.get("Precedence", "")).lower() in
                             ("bulk", "list", "junk") or str(h.get("Auto-Submitted", "no")).lower() != "no"})
        return rows

    def _collect(self, addr: str, pw: str) -> list[dict[str, Any]]:
        m = _connect(addr, pw)
        try:
            since = U.now() - timedelta(days=WINDOW_DAYS)
            inbox = self._fetch_headers(m, "INBOX", since)
            sent_folder = self._sent_folder(m)
            sent = self._fetch_headers(m, sent_folder, since) if sent_folder else []
            replied: dict[int, datetime] = {}
            for r in sent:
                if r["thrid"] is not None:
                    replied[r["thrid"]] = max(replied.get(r["thrid"], r["dt"]), r["dt"])
            me = addr.lower()
            cand = [r for r in inbox if r["dt"] >= since and r["addr"] != me and not r["auto"]
                    and not _AUTO_LOCAL.search(r["addr"].split("@")[0])
                    and not (r["thrid"] in replied and replied[r["thrid"]] >= r["dt"])]
            # one entry per thread: the newest message
            best: dict[Any, dict[str, Any]] = {}
            for r in cand:
                k = r["thrid"] or r["uid"]
                if k not in best or r["dt"] > best[k]["dt"]:
                    best[k] = r
            picked = sorted(best.values(), key=lambda r: r["dt"], reverse=True)[:MAX_ITEMS]
            m.select("INBOX", readonly=True)
            for r in picked:
                typ, data = m.uid("FETCH", r["uid"], "(BODY.PEEK[]<0.30000>)")
                its = _items(data) if typ == "OK" else []
                r["snippet"] = _snippet(its[0][1]) if its else ""
            return picked
        finally:
            try:
                m.logout()
            except Exception:  # noqa: BLE001
                pass

    async def needs_reply(self) -> list[dict[str, Any]]:
        addr, pw = self._creds()
        try:
            rows = await asyncio.to_thread(self._collect, addr, pw)
        except imaplib.IMAP4.error as e:
            raise _login_error(e) from None
        except OSError:
            raise U.ConnectorError("Could not reach Gmail (network error)") from None
        return [{"id": f"gmail:{r['thrid']:x}" if r["thrid"] else f"gmail:uid{r['uid']}",
                 "from": U.clip(r["name"] or r["addr"].split("@")[0], 60), "subject": U.clip(r["subject"], 100),
                 "snippet": r.get("snippet", ""), "received_iso": r["dt"].isoformat(timespec="minutes"),
                 "unread": not r["seen"],
                 "url": _thread_url(r["thrid"]) if r["thrid"] else "https://mail.google.com/mail/u/0/#inbox"}
                for r in rows]

    async def health(self) -> tuple[bool, str | None]:
        try:
            a, p = self._creds()

            def ping() -> None:
                _connect(a, p).logout()
            await asyncio.to_thread(ping)
            return True, None
        except imaplib.IMAP4.error as e:
            return False, str(_login_error(e))
        except Exception as e:  # noqa: BLE001
            return False, U.describe_http_error(e)

    async def snapshot(self) -> dict[str, Any]:
        try:
            return {"needs_reply": await self.needs_reply(), "window_days": WINDOW_DAYS}
        except Exception as e:  # noqa: BLE001
            return {"needs_reply": [], "error": U.describe_http_error(e)}


gmail = register(GmailConnector())


@tool(name="gmail_needs_reply", tier=Tier.SAFE, private=True,
      description="Unanswered emails from the last 3 days that probably need a reply (sender, subject, snippet, link). Read-only.",
      schema={"type": "object", "properties": {}})
async def gmail_needs_reply(**_: Any) -> dict[str, Any]:
    s = await gmail.snapshot()
    return {"ok": "error" not in s, **s}
