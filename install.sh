#!/bin/bash
# Install JS8 Direct and its JS8Call 3.0.3 build on EmComm Tools (Debian 12).
# ETC's own JS8Call 2.2.0 is not touched.
#
# Usage (from an unpacked release folder):
#   sudo ./install.sh                       install
#   sudo ./install.sh --js8call FILE.tar.gz install, JS8Call bundle from FILE
#   sudo ./install.sh --uninstall           remove (keeps users' contacts and chats)
set -euo pipefail

SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APP_ID="io.github.js8direct.JS8Direct"
APP_DIR=/opt/js8-direct
JS8_DIR=/opt/js8call-3.0.3
BIN_LINK=/usr/local/bin/js8-direct
DESKTOP=/usr/share/applications/${APP_ID}.desktop
ICON=/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg
JS8_BUNDLE="$(ls "$SRC"/js8call-3.0.3-*.tar.gz 2>/dev/null | head -1 || true)"

die() { echo "ERROR: $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run with sudo: sudo $0 $*"

uninstall() {
  rm -rf "$APP_DIR" "$JS8_DIR"
  rm -f "$BIN_LINK" "$DESKTOP" "$ICON"
  command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
  command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
  echo "JS8 Direct removed. Contacts and chats in each user's ~/.local/share/js8-direct were kept."
}

while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) uninstall; exit 0 ;;
    --js8call) JS8_BUNDLE="$2"; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done

# 1. Check what JS8 Direct needs (already on ETC; nothing is downloaded)
missing=()
for pkg in python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 jq; do
  dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "ok installed" || missing+=("$pkg")
done
[ ${#missing[@]} -eq 0 ] || die "missing packages: ${missing[*]} (sudo apt install ${missing[*]})"

# 2. JS8Call 3.0.3 (Debian 12 build)
if [ -n "$JS8_BUNDLE" ]; then
  [ -f "$JS8_BUNDLE" ] || die "JS8Call bundle not found: $JS8_BUNDLE"
  echo "Installing JS8Call 3.0.3 to $JS8_DIR"
  rm -rf "$JS8_DIR"
  mkdir -p "$JS8_DIR"
  tar xzf "$JS8_BUNDLE" -C "$JS8_DIR" --no-same-owner -m
  [ -x "$JS8_DIR/AppRun" ] || die "bundle has no AppRun: $JS8_BUNDLE"
elif [ ! -x "$JS8_DIR/AppRun" ]; then
  die "no JS8Call 3.0.3 bundle next to install.sh and none in $JS8_DIR (use --js8call FILE)"
fi

# 3. JS8 Direct
echo "Installing JS8 Direct to $APP_DIR"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/tools"
cp -r "$SRC/bin" "$SRC/js8_direct" "$APP_DIR/"
cp "$SRC/tools/mock_js8call.py" "$SRC/tools/seed_demo.py" "$APP_DIR/tools/"
cp "$SRC/README.md" "$SRC/DESIGN.md" "$APP_DIR/"
find "$APP_DIR" -name __pycache__ -prune -exec rm -rf {} +
chmod -R a+rX "$APP_DIR"
chmod 755 "$APP_DIR/bin/js8-direct"
ln -sf "$APP_DIR/bin/js8-direct" "$BIN_LINK"

# 4. App grid entry and icon
install -Dm644 "$SRC/data/${APP_ID}.svg" "$ICON"
install -Dm644 "$SRC/data/${APP_ID}.desktop" "$DESKTOP"
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true

echo "Done. Start JS8 Direct from the app grid, or run: js8-direct"
