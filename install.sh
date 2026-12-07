#!/bin/bash
# Install JS8 Direct and its JS8Call 3.0.3 build on EmComm Tools (Debian 12).
# ETC's own JS8Call 2.2.0 is not touched.
#
# Usage (from a git clone):
#   sudo ./install.sh                       install or update
#   sudo ./install.sh --js8call FILE.tar.gz use this JS8Call bundle (offline install)
#   sudo ./install.sh --uninstall           remove (keeps users' contacts and chats)
#
# JS8Call 3.0.3 (our Debian 12 build) is not in git. install.sh uses
# js8call-3.0.3-deb12.tar.gz from next to it if there, otherwise downloads it
# from the GitHub release below. Either way it must match JS8CALL_SHA256.
# It is skipped when the same build is already installed.
set -euo pipefail

SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APP_ID="io.github.js8direct.JS8Direct"
APP_DIR=/opt/js8-direct
JS8_DIR=/opt/js8call-3.0.3
BIN_LINK=/usr/local/bin/js8-direct
DESKTOP=/usr/share/applications/${APP_ID}.desktop
ICON=/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg
JS8CALL_FILE=js8call-3.0.3-deb12.tar.gz
JS8CALL_URL=https://github.com/mleo40/js8-direct/releases/download/js8call-3.0.3-deb12/${JS8CALL_FILE}
JS8CALL_SHA256=1b298d681f36b50b1c6beff5f40e70f1f6495a25bdcb9dd300a9e5de9c7c2ac7
JS8_BUNDLE=""
[ -f "$SRC/$JS8CALL_FILE" ] && JS8_BUNDLE="$SRC/$JS8CALL_FILE"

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

# 1. Check what JS8 Direct needs (already on ETC)
missing=()
for pkg in python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 jq curl; do
  dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "ok installed" || missing+=("$pkg")
done
[ ${#missing[@]} -eq 0 ] || die "missing packages: ${missing[*]} (sudo apt install ${missing[*]})"

# 2. JS8Call 3.0.3 (Debian 12 build)
if [ -x "$JS8_DIR/AppRun" ] && [ "$(cat "$JS8_DIR/.bundle-sha256" 2>/dev/null)" = "$JS8CALL_SHA256" ]; then
  echo "JS8Call 3.0.3 already installed in $JS8_DIR"
else
  TMP=""
  if [ -z "$JS8_BUNDLE" ]; then
    TMP=$(mktemp -d)
    trap 'rm -rf "$TMP"' EXIT
    JS8_BUNDLE="$TMP/$JS8CALL_FILE"
    echo "Downloading JS8Call 3.0.3 (about 64 MB)"
    curl -fL --progress-bar -o "$JS8_BUNDLE" "$JS8CALL_URL" \
      || die "download failed. Offline: copy $JS8CALL_FILE next to install.sh, or use --js8call FILE"
  fi
  [ -f "$JS8_BUNDLE" ] || die "JS8Call bundle not found: $JS8_BUNDLE"
  echo "$JS8CALL_SHA256  $JS8_BUNDLE" | sha256sum -c --quiet - \
    || die "$JS8_BUNDLE does not match the expected SHA-256"
  echo "Installing JS8Call 3.0.3 to $JS8_DIR"
  rm -rf "$JS8_DIR"
  mkdir -p "$JS8_DIR"
  tar xzf "$JS8_BUNDLE" -C "$JS8_DIR" --no-same-owner -m
  [ -x "$JS8_DIR/AppRun" ] || die "bundle has no AppRun: $JS8_BUNDLE"
  echo "$JS8CALL_SHA256" > "$JS8_DIR/.bundle-sha256"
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
