"""Untrusted-content fencing. Everything from connectors, tools, files or the web goes through here."""
from __future__ import annotations

import html
import re
import secrets
import unicodedata

# Any tag whose name starts with "untrusted" (plain, or the random per-turn `untrusted-<hex>`).
_CLOSE = re.compile(r"<\s*/\s*untrusted", re.IGNORECASE)
_OPEN = re.compile(r"<\s*untrusted", re.IGNORECASE)
_SRC_BAD = re.compile(r"[^A-Za-z0-9_.:@/\- ]")
_FILLERS = {"\u3164", "\u115f", "\u1160", "\uffa0", "\u2800"}
_TAG_OK = re.compile(r"^untrusted(-[0-9a-f]{4,32})?$")


def new_tag() -> str:
    """A random per-turn fence tag name, e.g. `untrusted-9f3a1c7e`; unguessable by injected content."""
    return f"untrusted-{secrets.token_hex(4)}"


def normalize(text: str) -> str:
    """Fold lookalikes before defanging: HTML entities, NFKC (fullwidth etc.), drop format chars (Cf)."""
    for _ in range(3):  # nested entity encodings
        un = html.unescape(text)
        if un == text:
            break
        text = un
    text = unicodedata.normalize("NFKD", text)
    # Drop format chars (Cf), combining marks (Mn: ú -> u) and Hangul/halfwidth filler lookalikes of blanks.
    text = "".join(ch for ch in text
                   if unicodedata.category(ch) not in ("Cf", "Mn") and ch not in _FILLERS)
    return unicodedata.normalize("NFC", text)


def fence(source: str, text: str, *, limit: int = 8000, tag: str | None = None) -> str:
    """Wrap text as data. Fence markers inside the text are defanged so it cannot break out."""
    tag = tag if tag and _TAG_OK.match(tag) else "untrusted"
    src = _SRC_BAD.sub("_", normalize(source))[:80]
    body = normalize(text)
    body = body if len(body) <= limit else body[:limit] + "\n…[truncated]"
    body = _CLOSE.sub(lambda _m: "<\\/untrusted", body)
    body = _OPEN.sub(lambda _m: "<\\untrusted", body)
    return f'<{tag} source="{src}">\n{body}\n</{tag}>'
