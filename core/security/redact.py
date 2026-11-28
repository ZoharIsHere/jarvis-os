"""Redaction of secrets from logs, audit rows, and error strings."""
from __future__ import annotations

import logging
import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ***"),
    (re.compile(r"\bntn_[A-Za-z0-9]{8,}"), "ntn_***"),
    (re.compile(r"\bsecret_[A-Za-z0-9]{20,}"), "secret_***"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "AIza***"),
    (re.compile(r"\bgsk_[0-9A-Za-z]{16,}"), "gsk_***"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "sk-***"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "gh_***"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}"), "jwt.***"),
    (re.compile(r"(?i)(x-jarvis-token|x-goog-api-key|authorization|api[_-]?key|token|secret|passwd|password|pwd)"
                r"(\"?\s*[:=]\s*\"?)([^\s\"',;&}]{3,})"), r"\1\2***"),
    (re.compile(r"(?i)([?&](?:key|token|api_key|access_token|password)=)[^&\s]+"), r"\1***"),
    (re.compile(r"\b[0-9a-f]{64}\b"), "<hex64>"),
]


def redact(text: object) -> str:
    s = text if isinstance(text, str) else str(text)
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    return s


class RedactingFilter(logging.Filter):
    """Scrubs the formatted message and args of every record that passes through a handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        record.msg = redact(msg)
        record.args = ()
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def install_log_redaction(root: logging.Logger | None = None) -> None:
    """Attach the filter to every handler of the root logger (idempotent)."""
    root = root or logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in h.filters):
            h.addFilter(RedactingFilter())
