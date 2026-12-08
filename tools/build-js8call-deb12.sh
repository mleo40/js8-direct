#!/bin/bash
# Build JS8Call 3.0.3 on Debian 12 (bookworm) so it runs with glibc 2.36.
# Runs inside a debian:12 container with /build mounted:
#   mkdir -p ~/.cache/js8-build && cp -r tools/build-js8call-deb12.sh patches ~/.cache/js8-build/
#   cd ~/.cache/js8-build && podman run --rm -v $PWD:/build:Z docker.io/library/debian:12 \
#     bash /build/build-js8call-deb12.sh
#   tar czf js8call-3.0.3-deb12.tar.gz -C AppDir .
# Uses Qt 6.9.3 official binaries (aqtinstall), Hamlib 4.7.1, Debian boost/fftw.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
B=/build
JOBS=$(nproc)

apt-get update -q
apt-get install -y -q \
  build-essential cmake ninja-build git curl ca-certificates pkg-config file patchelf \
  python3-venv autoconf automake libtool texinfo \
  libboost1.81-dev libfftw3-dev libusb-1.0-0-dev libudev-dev \
  libgl-dev libegl-dev libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 \
  libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 \
  libxcb-xkb1 libxcb-xinput0 libwayland-client0 libwayland-cursor0 libwayland-egl1 \
  libpulse0 libasound2 libx11-xcb1 libsm6 libice6 libxrender1 libxi6 \
  libxrandr2 libxext6 libxfixes3 libdrm2 libva2 libva-drm2 libva-x11-2 libvdpau1 libgbm1 \
  libssl3 libxcomposite1 libxdamage1 libxtst6 libxcb-xfixes0 libxcb-sync1 libxcb-shm0

# 1. Qt 6.9.3 official binaries (built for old glibc) via aqtinstall
if [ ! -d $B/qt/6.9.3 ]; then
  python3 -m venv $B/venv
  $B/venv/bin/pip install -q aqtinstall
  $B/venv/bin/aqt install-qt linux desktop 6.9.3 linux_gcc_64 \
    -m qtmultimedia qtserialport -O $B/qt
fi
QTDIR=$(ls -d $B/qt/6.9.3/gcc_64)

# 2. Hamlib 4.7.1 from source
if [ ! -e $B/hamlib/lib/libhamlib.so ]; then
  cd $B
  [ -e hamlib-4.7.1.tar.gz ] || curl -sSL -O https://github.com/Hamlib/Hamlib/releases/download/4.7.1/hamlib-4.7.1.tar.gz
  rm -rf hamlib-4.7.1 && tar xzf hamlib-4.7.1.tar.gz && cd hamlib-4.7.1
  ./configure -q --prefix=$B/hamlib --disable-static --without-cxx-binding --without-perl-binding --without-python-binding --without-tcl-binding
  make -s -j$JOBS && make -s install
fi

# 3. JS8Call 3.0.3
cd $B
[ -d JS8Call-improved ] || git clone -q https://github.com/JS8Call-improved/JS8Call-improved.git
cd JS8Call-improved && git checkout -q -f v3.0.3
# JS8 Direct patches (copy the repo's patches/ folder next to this script)
# (applied in name order; a patch that doesn't apply stops the build)
for p in $B/patches/*.patch; do
  [ -e "$p" ] || continue
  git apply "$p"
  echo "applied $(basename "$p")"
done
if [ ! -d build ]; then
  mkdir build && cd build
  cmake -G Ninja \
    -DCMAKE_PREFIX_PATH="$QTDIR;$B/hamlib" \
    -DHAMLIB_ROOT="$B/hamlib" \
    -DCMAKE_BUILD_TYPE=Release ..
  cd ..
fi
ninja -C build -j$JOBS

# 4. Bundle into an AppDir (usable as /opt/js8call-3.0.3) and an AppImage
cd $B
for t in linuxdeploy linuxdeploy-plugin-qt; do
  [ -e $t.AppImage ] || curl -sSL -o $t.AppImage https://github.com/linuxdeploy/$t/releases/download/continuous/$t-x86_64.AppImage
  chmod +x $t.AppImage
done
rm -rf AppDir && mkdir -p AppDir/usr/bin
cp JS8Call-improved/build/JS8Call AppDir/usr/bin/
cat > AppDir/js8call.desktop <<EOF
[Desktop Entry]
Type=Application
Name=JS8Call
Exec=JS8Call
Icon=js8call
Terminal=false
Categories=HamRadio;Network;
EOF
cp JS8Call-improved/artwork/icon_128.svg AppDir/js8call.svg
export APPIMAGE_EXTRACT_AND_RUN=1 QMAKE=$QTDIR/bin/qmake
export LD_LIBRARY_PATH=$B/hamlib/lib:$QTDIR/lib
export EXTRA_PLATFORM_PLUGINS="libqwayland-egl.so;libqwayland-generic.so"
export EXTRA_QT_PLUGINS="multimedia"
./linuxdeploy.AppImage --appdir AppDir --executable AppDir/usr/bin/JS8Call \
  --desktop-file AppDir/js8call.desktop --icon-file AppDir/js8call.svg \
  --plugin qt --output appimage
ls -la $B/*.AppImage
echo "max glibc needed:"
find AppDir -type f \( -name '*.so*' -o -name JS8Call \) -exec objdump -T {} \; 2>/dev/null \
  | grep -o 'GLIBC_2\.[0-9]*' | sort -uV | tail -1
