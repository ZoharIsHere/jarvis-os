#!/usr/bin/env python3
"""Replace the __TAURI_PUBKEY__ placeholder in desktop/src-tauri/tauri.conf.json.

Reads the minisign public key from the TAURI_SIGNING_PUBLIC_KEY environment variable.
Runs only on the release runner; the change is never committed.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PLACEHOLDER = "__TAURI_PUBKEY__"
CONF = Path(__file__).resolve().parent.parent / "desktop" / "src-tauri" / "tauri.conf.json"


def main() -> int:
    key = os.environ.get("TAURI_SIGNING_PUBLIC_KEY", "").strip()
    if not key:
        print("error: TAURI_SIGNING_PUBLIC_KEY is not set", file=sys.stderr)
        return 1
    if any(ch in key for ch in '"\\\n\r'):
        print("error: public key contains characters that would break JSON", file=sys.stderr)
        return 1
    text = CONF.read_text(encoding="utf-8")
    if PLACEHOLDER not in text:
        print(f"error: {PLACEHOLDER} not found in {CONF}", file=sys.stderr)
        return 1
    CONF.write_text(text.replace(PLACEHOLDER, key), encoding="utf-8")
    print("updater public key injected")
    return 0


if __name__ == "__main__":
    sys.exit(main())
