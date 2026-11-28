"""Untrusted-content fencing. Everything from connectors, tools, files or the web goes through here."""
from __future__ import annotations

import re

_CLOSE = re.compile(r"</\s*untrusted", re.IGNORECASE)
_OPEN = re.compile(r"<\s*untrusted", re.IGNORECASE)
_SRC_BAD = re.compile(r"[^A-Za-z0-9_.:@/\- ]")


def fence(source: str, text: str, *, limit: int = 8000) -> str:
    """Wrap text as data. Fence markers inside the text are defanged so it cannot break out."""
    src = _SRC_BAD.sub("_", source)[:80]
    body = text if len(text) <= limit else text[:limit] + "\n…[truncated]"
    body = _CLOSE.sub(lambda _m: "<\\/untrusted", body)
    body = _OPEN.sub(lambda _m: "<\\untrusted", body)
    return f'<untrusted source="{src}">\n{body}\n</untrusted>'
