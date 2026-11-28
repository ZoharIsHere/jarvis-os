#!/usr/bin/env python3
"""Apply one release version to every platform manifest.

  python scripts/set_version.py v1.4.2

Updates:
  desktop/src-tauri/tauri.conf.json   "version"
  desktop/package.json                "version"
  desktop/src-tauri/Cargo.toml        [package] version
  mobile/version.properties           versionName, versionCode (generated)
Writes build/version.json for later steps (make_latest_json.py reads it).

versionCode = major * 10000 + minor * 100 + patch (prerelease suffix ignored).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?$")


def parse(raw: str) -> tuple[str, int]:
    version = raw[1:] if raw.startswith("v") else raw
    match = SEMVER.match(version)
    if not match:
        raise SystemExit(f"error: '{raw}' is not a semver tag such as v1.4.2")
    major, minor, patch = (int(g) for g in match.groups()[:3])
    if minor > 99 or patch > 99:
        raise SystemExit("error: minor and patch must be <= 99 for versionCode")
    return version, major * 10000 + minor * 100 + patch


def set_json_version(path: Path, version: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def set_cargo_version(path: Path, version: str) -> None:
    text = path.read_text(encoding="utf-8")
    # Replace only the first top-level `version = "..."`, which sits in [package].
    new, count = re.subn(r'(?m)^version\s*=\s*"[^"]*"', f'version = "{version}"', text, count=1)
    if count != 1:
        raise SystemExit(f"error: no version line found in {path}")
    path.write_text(new, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: set_version.py <vX.Y.Z>", file=sys.stderr)
        return 2
    version, code = parse(argv[1])

    set_json_version(ROOT / "desktop" / "src-tauri" / "tauri.conf.json", version)
    set_json_version(ROOT / "desktop" / "package.json", version)
    set_cargo_version(ROOT / "desktop" / "src-tauri" / "Cargo.toml", version)

    props = ROOT / "mobile" / "version.properties"
    props.parent.mkdir(parents=True, exist_ok=True)
    props.write_text(f"versionName={version}\nversionCode={code}\n", encoding="utf-8")

    build_dir = ROOT / "build"
    build_dir.mkdir(exist_ok=True)
    info = {"version": version, "version_name": version, "version_code": code}
    (build_dir / "version.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
