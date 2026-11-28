#!/usr/bin/env python3
"""Generate release signing material and print it once for GitHub Actions secrets.

  python scripts/gen_keys.py              # Tauri updater key + Android keystore
  python scripts/gen_keys.py --skip-android
  python scripts/gen_keys.py --skip-tauri

Files are created in a temporary directory and deleted before the script exits.
Nothing is written into the repository. Copy each value into
GitHub -> Settings -> Secrets and variables -> Actions, then store the output in a
password manager. Rerunning this script creates NEW keys; existing installs can only
update if they keep trusting the key they were installed with.
"""
from __future__ import annotations

import argparse
import base64
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IS_WINDOWS = os.name == "nt"
ANDROID_ALIAS = "jarvis-release"


def section(title: str) -> None:
    print(f"\n===== {title} =====")


def gen_tauri(tmp: Path) -> None:
    npx = shutil.which("npx")
    if npx is None:
        raise SystemExit("error: npx not found; install Node.js 20+ first")
    key_file = tmp / "jarvis-updater.key"
    password = secrets.token_urlsafe(24)
    cmd = [
        npx, "--yes", "@tauri-apps/cli@2", "signer", "generate",
        "-w", str(key_file), "-p", password, "--ci", "-f",
    ]
    subprocess.run(cmd, check=True, shell=IS_WINDOWS)
    private_key = key_file.read_text(encoding="utf-8").strip()
    public_key = Path(str(key_file) + ".pub").read_text(encoding="utf-8").strip()

    section("Tauri updater (GitHub secrets)")
    print(f"TAURI_SIGNING_PRIVATE_KEY={private_key}")
    print(f"TAURI_SIGNING_PRIVATE_KEY_PASSWORD={password}")
    print(f"TAURI_SIGNING_PUBLIC_KEY={public_key}")


def gen_android(tmp: Path) -> None:
    keytool = shutil.which("keytool")
    if keytool is None:
        raise SystemExit("error: keytool not found; install a JDK 17 and add its bin folder to PATH")
    store = tmp / "jarvis-release.keystore"
    password = secrets.token_urlsafe(24)
    cmd = [
        keytool, "-genkeypair", "-v",
        "-keystore", str(store), "-storetype", "PKCS12",
        "-alias", ANDROID_ALIAS, "-keyalg", "RSA", "-keysize", "4096", "-validity", "10000",
        "-storepass", password, "-keypass", password,
        "-dname", "CN=JARVIS-OS",
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    encoded = base64.b64encode(store.read_bytes()).decode("ascii")

    section("Android release signing (GitHub secrets)")
    print(f"ANDROID_KEYSTORE_B64={encoded}")
    print(f"ANDROID_KEYSTORE_PASSWORD={password}")
    print(f"ANDROID_KEY_ALIAS={ANDROID_ALIAS}")
    print(f"ANDROID_KEY_PASSWORD={password}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-tauri", action="store_true")
    parser.add_argument("--skip-android", action="store_true")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="jarvis-keys-"))
    try:
        if not args.skip_tauri:
            gen_tauri(tmp)
        if not args.skip_android:
            gen_android(tmp)
        print(
            "\nSave these values now. They are not stored anywhere else. "
            "Do not commit them, and do not paste them into chat.",
            file=sys.stderr,
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
