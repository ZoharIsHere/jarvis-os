"""Secrets owned by the core itself (connectors declare their own via SecretSpec)."""
from __future__ import annotations

from core.connectors.base import SecretSpec

CORE_SECRETS: list[SecretSpec] = [
    SecretSpec("GEMINI_API_KEY", "Google Gemini API key (cloud reasoning, free tier)",
               "https://aistudio.google.com/apikey", required=False),
    SecretSpec("GROQ_API_KEY", "Groq API key (optional cloud fallback)",
               "https://console.groq.com/keys", required=False),
]
