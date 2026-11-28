#!/usr/bin/env python3
"""Create or update one GitHub Actions repo secret.

  printf %s "$VALUE" | GH_TOKEN=... python scripts/put_secret.py OWNER/REPO SECRET_NAME

The value is read from stdin (never argv) and is never printed. It is encrypted with the
repository public key using a libsodium sealed box before it leaves the process.
Requires PyNaCl.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"


def encrypt(public_key_b64: str, value: str) -> str:
    """Seal `value` to the base64 Curve25519 public key; return base64 ciphertext."""
    from nacl import encoding, public

    key = public.PublicKey(public_key_b64.encode("ascii"), encoding.Base64Encoder())
    sealed = public.SealedBox(key).encrypt(value.encode("utf-8"))
    return base64.b64encode(sealed).decode("ascii")


def _call(method: str, url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "jarvis-os-bootstrap",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        # Report status only: the response never contains our value, but stay terse.
        raise SystemExit(f"GitHub API {method} {url.removeprefix(API)} failed: HTTP {exc.code}")
    return json.loads(raw) if raw else {}


def put_secret(repo: str, name: str, value: str, token: str) -> None:
    pk = _call("GET", f"{API}/repos/{repo}/actions/secrets/public-key", token)
    _call("PUT", f"{API}/repos/{repo}/actions/secrets/{name}", token, {
        "encrypted_value": encrypt(pk["key"], value),
        "key_id": pk["key_id"],
    })


def main(argv: list[str]) -> int:
    if len(argv) != 3 or "/" not in argv[1]:
        print("usage: put_secret.py OWNER/REPO SECRET_NAME  (value on stdin, GH_TOKEN in env)", file=sys.stderr)
        return 2
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        print("GH_TOKEN is not set", file=sys.stderr)
        return 2
    value = sys.stdin.read()
    if not value:
        print("empty value on stdin", file=sys.stderr)
        return 2
    put_secret(argv[1], argv[2], value, token)
    print(f"secret {argv[2]} stored")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
