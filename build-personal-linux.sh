#!/usr/bin/env bash
# Builds the personal Linux edition: public Linux bundle + personal samples and
# pre-seeded data (Zahar, Zahar 2, Nikita 4, Nikita 2, Dima, etc.).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VERSION="1.0.2"
APP_SRC="$ROOT/dist/Inkfont"
RELEASE_ROOT="$ROOT/release-personal-linux"
APP_DIR="$RELEASE_ROOT/Inkfont"

if [[ ! -d "$APP_SRC" ]]; then
  echo "Public Linux build not found in dist/Inkfont. Run ./build-linux.sh first." >&2
  exit 1
fi
if [[ ! -d "$ROOT/samples/personal" ]]; then
  echo "samples/personal not found." >&2
  exit 1
fi

rm -rf "$RELEASE_ROOT"
mkdir -p "$RELEASE_ROOT"
cp -a "$APP_SRC" "$APP_DIR"

mkdir -p "$APP_DIR/samples/personal"
for f in "$ROOT/samples/personal"/*; do
  [[ -f "$f" ]] && cp "$f" "$APP_DIR/samples/personal/"
done

if [[ -d "$ROOT/samples/broken" ]]; then
  mkdir -p "$APP_DIR/samples/broken"
  cp -a "$ROOT/samples/broken/." "$APP_DIR/samples/broken/"
fi

if [[ -d "$ROOT/samples/personal/data" ]]; then
  rm -rf "$APP_DIR/data"
  cp -a "$ROOT/samples/personal/data" "$APP_DIR/data"
fi
printf 'personal\n' > "$APP_DIR/.edition"

PORTABLE="$ROOT/dist/Inkfont-personal-${VERSION}-linux-x64.tar.gz"
rm -f "$PORTABLE"
tar -C "$RELEASE_ROOT" -czf "$PORTABLE" "Inkfont"
echo "Personal Linux portable: $PORTABLE"
