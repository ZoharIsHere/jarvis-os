"""Connector base class. Frozen interface (CONTRACT.md); CONNECTORS agent implements subclasses."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any


@dataclass
class SecretSpec:
    name: str          # keyring key, e.g. "NOTION_TOKEN"
    label: str         # shown in setup wizard
    help_url: str      # page the wizard opens so the user can copy the key
    required: bool = True
    kind: str = "paste"  # "paste" | "login" (username/password form → POST /setup/login/{id})
    #                      | "sso" (interactive browser sign-in in a HUD window → POST /setup/login/{id} {"mode":"sso"}
    #                        returns {"open_window": url}; the shell later POSTs {"mode":"cookie","cookie":...})


class Connector:
    id: str = ""
    name: str = ""
    private: bool = False            # True → data routed to local model only
    secrets: list[SecretSpec] = []
    refresh_minutes: int = 30

    async def login(self, **fields: Any) -> dict[str, Any] | None:
        """Only for kind=='login'/'sso' connectors: exchange credentials for a token, store via core.security.secrets.
        May return a dict that is merged into the /setup/login response (e.g. {"open_window": url})."""
        raise NotImplementedError

    async def health(self) -> tuple[bool, str | None]:
        """(ok, error_message). Must not raise."""
        raise NotImplementedError

    async def snapshot(self) -> dict[str, Any]:
        """Compact, recent summary used as context for thinking (keep < ~2k tokens when serialized).
        Plain data only. Core wraps it in <untrusted> fencing."""
        raise NotImplementedError
    # Connectors may also register tools with @tool in their own module (read tools SAFE, writes CONFIRM).


CONNECTORS: dict[str, Connector] = {}


def register(c: Connector) -> Connector:
    CONNECTORS[c.id] = c
    return c
