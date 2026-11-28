#!/usr/bin/env bash
# Development run: creates build/venv, installs core requirements (hardware libs skipped),
# starts `python -m core` in dev mode, then launches the Tauri dev window.
# Usage: scripts/dev.sh            (PYTHON=python3.11 scripts/dev.sh to pick an interpreter)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3}"
VENV="$ROOT/build/venv"
mkdir -p "$ROOT/build"

if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
fi
VPY="$VENV/bin/python"

"$VPY" -m pip install --quiet --upgrade pip
"$VPY" scripts/ci_requirements.py --out build/dev-requirements.txt
"$VPY" -m pip install --quiet -r build/dev-requirements.txt

export JARVIS_DEV=1
"$VPY" -m core &
CORE_PID=$!
trap 'kill "$CORE_PID" 2>/dev/null || true' EXIT INT TERM

cd "$ROOT/desktop"
if [ ! -d node_modules ]; then
  if [ -f package-lock.json ]; then npm ci; else npm install; fi
fi
npm run tauri dev
