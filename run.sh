#!/usr/bin/env bash
# Inkfont launcher for Linux / macOS.
# Automatically prepares a local .venv on first run if dependencies are missing.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

PY=""
for cand in \
  "${INKFONT_PYTHON:-}" \
  "$HERE/runtime/bin/python3" \
  "$HERE/runtime/bin/python" \
  "$HERE/.venv/bin/python3" \
  "$HERE/.venv/bin/python" \
  "$(dirname "$HERE")/.venv/bin/python3" \
  "$(dirname "$HERE")/.venv/bin/python"
do
  if [[ -n "$cand" && -x "$cand" ]]; then
    PY="$cand"
    break
  fi
done

if [[ -z "$PY" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    PY="$(command -v python3)"
  elif command -v python >/dev/null 2>&1; then
    PY="$(command -v python)"
  else
    echo "Python 3.10+ not found. Install python3 (e.g. sudo apt install python3 python3-venv python3-pip)." >&2
    exit 1
  fi
fi

LIBS="$(dirname "$HERE")/.pylibs"
if [[ -d "$LIBS" ]]; then
  export PYTHONPATH="$LIBS${PYTHONPATH:+:$PYTHONPATH}"
fi
export PYTHONIOENCODING="utf-8"

check_deps() {
  "$1" -c "import fontTools, pymupdf, numpy, PIL, lxml, pyphen" >/dev/null 2>&1
}

if ! check_deps "$PY"; then
  if [[ "$PY" != "$HERE/.venv/bin/"* ]]; then
    if [[ ! -x "$HERE/.venv/bin/python3" ]]; then
      echo "[inkfont] Creating local virtual environment in $HERE/.venv ..."
      if ! "$PY" -m venv "$HERE/.venv"; then
        echo "[inkfont] Failed to create .venv. On Debian/Ubuntu install: sudo apt install python3-venv" >&2
        exit 1
      fi
    fi
    PY="$HERE/.venv/bin/python3"
  fi
  if ! check_deps "$PY"; then
    echo "[inkfont] Installing Python dependencies..."
    "$PY" -m pip install --upgrade pip >/dev/null 2>&1 || true
    # Core libraries first; pywebview is optional (falls back to browser if GTK/WebKit isn't installed).
    "$PY" -m pip install fonttools pymupdf numpy pillow lxml pyphen
    "$PY" -m pip install pywebview >/dev/null 2>&1 || \
      echo "[inkfont] Note: pywebview skipped (optional); Inkfont will open in your default browser."
  fi
fi

echo "[inkfont] Python: $PY"
exec "$PY" "$HERE/app.py" "$@"
