#!/usr/bin/env bash
# Build the KWindowShadow shim (native/libenghelperkwin.so).
#
# Only needed when running from a source checkout; the RPM ships the built
# library.  Requires: cmake, gcc-c++, extra-cmake-modules,
# kf6-kwindowsystem-devel, qt6-qtbase-devel (Fedora package names).
set -euo pipefail

DESKTOP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cmake -S "$DESKTOP/native" -B "$DESKTOP/native/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$DESKTOP/native/build" --parallel
echo "==> $(ls "$DESKTOP"/enghelper/native/libenghelperkwin.so)"
