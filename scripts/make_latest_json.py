#!/usr/bin/env python3
"""Generate latest.json for the public releases repo.

Tauri updater format for Windows, plus an `android` object for the phone app.

  python scripts/make_latest_json.py \
      --version 1.4.2 \
      --installer dist/jarvis-os-1.4.2-windows-x64-setup.exe \
      --apk dist/jarvis-os-1.4.2-android.apk \
      --version-code 10402 \
      --base-url https://github.com/ZoharIsHere/jarvis-os-releases/releases/download/v1.4.2 \
      --out dist/latest.json

The installer's detached signature is read from <installer>.sig. The file names in
--installer and --apk must match the release asset names exactly, since the URLs are
built from them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(
    version: str,
    installer: Path,
    apk: Path,
    version_code: int,
    base_url: str,
    notes: str,
) -> dict:
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", version):
        raise SystemExit(f"error: invalid version '{version}'")
    sig_path = Path(str(installer) + ".sig")
    for required in (installer, sig_path, apk):
        if not required.is_file():
            raise SystemExit(f"error: missing {required}")
    signature = sig_path.read_text(encoding="utf-8").strip()
    base = base_url.rstrip("/")
    return {
        "version": version,
        "notes": notes,
        "pub_date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": {
            "windows-x86_64": {
                "signature": signature,
                "url": f"{base}/{installer.name}",
            }
        },
        "android": {
            "version_code": version_code,
            "version_name": version,
            "url": f"{base}/{apk.name}",
            "sha256": sha256(apk),
        },
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--version-code", type=int, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    manifest = build_manifest(
        args.version, args.installer, args.apk, args.version_code, args.base_url, args.notes
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
