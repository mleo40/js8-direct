#!/bin/bash
# Make the one-file release: JS8 Direct + JS8Call 3.0.3 (Debian 12 build) + install.sh
# Usage: tools/make-release.sh [js8call-3.0.3-deb12.tar.gz]
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
JS8_TGZ="${1:-$HOME/.cache/js8-build/js8call-3.0.3-deb12.tar.gz}"
[ -f "$JS8_TGZ" ] || { echo "JS8Call bundle not found: $JS8_TGZ" >&2; exit 1; }
VERSION=$(python3 -I -c 'import re;print(re.search(r"\"(.+)\"",open("js8_direct/__init__.py").read()).group(1))')
NAME="js8-direct-${VERSION}-amd64"
rm -rf "dist/$NAME" "dist/$NAME.tar.gz"
mkdir -p "dist/$NAME/tools"
cp -r bin js8_direct data install.sh README.md DESIGN.md "dist/$NAME/"
cp tools/mock_js8call.py tools/seed_demo.py "dist/$NAME/tools/"
cp "$JS8_TGZ" "dist/$NAME/js8call-3.0.3-deb12.tar.gz"
find "dist/$NAME" -name __pycache__ -prune -exec rm -rf {} +
tar czf "dist/$NAME.tar.gz" -C dist "$NAME"
rm -rf "dist/$NAME"
sha256sum "dist/$NAME.tar.gz"
