#!/usr/bin/env bash
# Installs (or removes with --uninstall) a Linux desktop menu entry for Inkfont.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"
DESKTOP_FILE="$APP_DIR/inkfont.desktop"
ICON_FILE="$ICON_DIR/inkfont.png"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$DESKTOP_FILE" "$ICON_FILE"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" || true
  echo "Inkfont desktop entry removed."
  exit 0
fi

mkdir -p "$APP_DIR" "$ICON_DIR"

if [[ -f "$HERE/assets/app.png" ]]; then
  cp "$HERE/assets/app.png" "$ICON_FILE"
elif [[ -f "$HERE/_internal/assets/app.png" ]]; then
  cp "$HERE/_internal/assets/app.png" "$ICON_FILE"
fi

if [[ -x "$HERE/Inkfont" ]]; then
  EXEC_CMD="$HERE/Inkfont"
else
  EXEC_CMD="$HERE/run.sh"
fi

cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Name=Inkfont
Comment=Single-line SVG font studio for pen plotters
Comment[ru]=Студия однолинейных SVG-шрифтов для перьевого плоттера
Exec=$EXEC_CMD %U
Icon=inkfont
Terminal=false
Type=Application
Categories=Graphics;VectorGraphics;
StartupWMClass=Inkfont
EOF

chmod 0644 "$DESKTOP_FILE"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" || true
echo "Installed: $DESKTOP_FILE"
