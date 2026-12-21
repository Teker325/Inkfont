#!/usr/bin/env bash
# Builds Inkfont for Linux x86_64:
#   1. PyInstaller bundle (dist/Inkfont/Inkfont)
#   2. Portable archive (dist/Inkfont-1.0.0-linux-x64.tar.gz)
#   3. Debian/Ubuntu package (installer/Inkfont-1.0.0-amd64.deb) when dpkg-deb is available
#   4. AppImage (dist/Inkfont-1.0.0-x86_64.AppImage) when appimagetool is available
#
# Public release only: bundles Czizh Pen 2, Hershey Sans 1-stroke and RibbonDemo-SVG.
# Personal fonts are never included here (use build-personal-linux.sh for personal edition).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VERSION="1.0.0"
PY=""
for cand in "${INKFONT_PYTHON:-}" "$ROOT/.venv/bin/python3" "$ROOT/.venv/bin/python" "$(dirname "$ROOT")/.venv/bin/python3"; do
  if [[ -n "$cand" && -x "$cand" ]]; then
    PY="$cand"
    break
  fi
done
if [[ -z "$PY" ]]; then
  PY="$(command -v python3 || command -v python)"
fi

export PYTHONIOENCODING="utf-8"

echo "==> [1/4] Building PyInstaller Linux bundle with $PY"
rm -rf "$ROOT/dist/Inkfont"
"$PY" -m PyInstaller --noconfirm --clean Inkfont.spec

APP_DIR="$ROOT/dist/Inkfont"
chmod +x "$APP_DIR/Inkfont"
cp "$ROOT/run.sh" "$APP_DIR/run.sh"
cp "$ROOT/install-desktop.sh" "$APP_DIR/install-desktop.sh"
cp "$ROOT/requirements.txt" "$APP_DIR/requirements.txt"
chmod +x "$APP_DIR/run.sh" "$APP_DIR/install-desktop.sh"

# Bundle a local Python runtime for child pipeline scripts (scan/TTF/specimen/variants)
if [[ "${1:-}" != "--skip-runtime" ]]; then
  echo "==> Preparing bundled Python runtime for child scripts"
  "$PY" -m venv --copies "$APP_DIR/runtime"
  "$APP_DIR/runtime/bin/python3" -m pip install --upgrade pip >/dev/null 2>&1 || true
  "$APP_DIR/runtime/bin/python3" -m pip install fonttools pymupdf numpy pillow lxml pyphen
fi

# Create a small launcher wrapper that runs the frozen binary
cat > "$APP_DIR/inkfont.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONIOENCODING="utf-8"
exec "$HERE/Inkfont" "$@"
EOF
chmod +x "$APP_DIR/inkfont.sh"

# Ensure no personal files ever leak into the public build
rm -rf "$APP_DIR/data" "$APP_DIR/samples" "$APP_DIR/_internal/samples"

echo "==> [2/4] Creating portable Linux archive"
PORTABLE="$ROOT/dist/Inkfont-${VERSION}-linux-x64.tar.gz"
rm -f "$PORTABLE"
tar -C "$ROOT/dist" -czf "$PORTABLE" "Inkfont"
echo "Portable: $PORTABLE"

echo "==> [3/4] Building .deb package"
mkdir -p "$ROOT/installer"
if command -v dpkg-deb >/dev/null 2>&1; then
  DEB_STAGE="$ROOT/build/deb-stage"
  rm -rf "$DEB_STAGE"
  mkdir -p "$DEB_STAGE/DEBIAN" \
           "$DEB_STAGE/opt/Inkfont" \
           "$DEB_STAGE/usr/bin" \
           "$DEB_STAGE/usr/share/applications" \
           "$DEB_STAGE/usr/share/icons/hicolor/256x256/apps"

  cp -a "$APP_DIR/." "$DEB_STAGE/opt/Inkfont/"
  if [[ -f "$ROOT/assets/app.png" ]]; then
    cp "$ROOT/assets/app.png" "$DEB_STAGE/usr/share/icons/hicolor/256x256/apps/inkfont.png"
  fi

  cat > "$DEB_STAGE/usr/bin/inkfont" <<'EOF'
#!/usr/bin/env bash
exec /opt/Inkfont/Inkfont "$@"
EOF
  chmod 0755 "$DEB_STAGE/usr/bin/inkfont"

  cat > "$DEB_STAGE/usr/share/applications/inkfont.desktop" <<EOF
[Desktop Entry]
Name=Inkfont
Comment=Single-line SVG font studio for pen plotters
Comment[ru]=Студия однолинейных SVG-шрифтов для перьевого плоттера
Exec=/usr/bin/inkfont %U
Icon=inkfont
Terminal=false
Type=Application
Categories=Graphics;VectorGraphics;
StartupWMClass=Inkfont
EOF

  INSTALLED_KB="$(du -sk "$DEB_STAGE/opt/Inkfont" | awk '{print $1}')"
  cat > "$DEB_STAGE/DEBIAN/control" <<EOF
Package: inkfont
Version: ${VERSION}
Section: graphics
Priority: optional
Architecture: amd64
Installed-Size: ${INSTALLED_KB}
Maintainer: Inkfont <https://github.com/Teker325/Inkfont>
Depends: python3, xdg-utils, fonts-dejavu-core | fonts-liberation
Recommends: python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Description: Single-line SVG font studio for pen plotters
 Local desktop application for creating single-line handwriting fonts from
 printed specimens or TTF/OTF fonts, repairing broken SVG fonts, editing
 glyphs node by node, and exporting SVG/TTF/variants.
EOF

  DEB_OUT="$ROOT/installer/Inkfont-${VERSION}-amd64.deb"
  rm -f "$DEB_OUT"
  dpkg-deb --build --root-owner-group -Zxz "$DEB_STAGE" "$DEB_OUT"
  rm -rf "$DEB_STAGE"
  echo "Debian package: $DEB_OUT"
else
  echo "dpkg-deb not found; skipping .deb build."
fi

echo "==> [4/4] Building AppImage (if appimagetool is available)"
APPIMAGETOOL=""
if command -v appimagetool >/dev/null 2>&1; then
  APPIMAGETOOL="$(command -v appimagetool)"
elif [[ -x "$ROOT/build/appimagetool-x86_64.AppImage" ]]; then
  APPIMAGETOOL="$ROOT/build/appimagetool-x86_64.AppImage"
fi

if [[ -n "$APPIMAGETOOL" ]]; then
  APPDIR="$ROOT/build/Inkfont.AppDir"
  rm -rf "$APPDIR"
  mkdir -p "$APPDIR"
  cp -a "$APP_DIR/." "$APPDIR/"
  if [[ -f "$ROOT/assets/app.png" ]]; then
    cp "$ROOT/assets/app.png" "$APPDIR/inkfont.png"
    ln -sf "inkfont.png" "$APPDIR/.DirIcon"
  fi

  cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HERE/Inkfont" "$@"
EOF
  chmod 0755 "$APPDIR/AppRun"
  chmod -R a+rX "$APPDIR"
  chmod 0755 "$APPDIR"

  cat > "$APPDIR/inkfont.desktop" <<'EOF'
[Desktop Entry]
Name=Inkfont
Comment=Single-line SVG font studio for pen plotters
Comment[ru]=Студия однолинейных SVG-шрифтов для перьевого плоттера
Exec=AppRun %U
Icon=inkfont
Terminal=false
Type=Application
Categories=Graphics;VectorGraphics;
StartupWMClass=Inkfont
EOF

  APPIMAGE_OUT="$ROOT/dist/Inkfont-${VERSION}-x86_64.AppImage"
  rm -f "$APPIMAGE_OUT"
  ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$APPDIR" "$APPIMAGE_OUT"
  chmod +x "$APPIMAGE_OUT"
  rm -rf "$APPDIR"
  echo "AppImage: $APPIMAGE_OUT"
else
  echo "appimagetool not found; skipping AppImage."
fi
