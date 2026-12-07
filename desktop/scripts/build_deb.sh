#!/usr/bin/env bash
# Build a self-contained Debian package for the PyQt6 desktop app.
#
#   bash desktop/scripts/build_deb.sh
#   sudo apt install ./dist/enghelper_0.3.0_all.deb
#
# No debhelper is required: the staging tree is assembled by hand and packed
# with dpkg-deb.  The 111 MB ECDICT database is shipped read-only under
# /usr/share/enghelper; user data goes to the XDG directories via the launcher.
set -euo pipefail

DESKTOP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd "$DESKTOP/.." && pwd)"
VERSION="$(cd "$DESKTOP" && PYTHONPATH="$DESKTOP" python3 -c 'from enghelper import __version__; print(__version__)')"
ARCH="all"
PKG="enghelper_${VERSION}_${ARCH}"
BUILD="$DESKTOP/build/deb"
STAGE="$BUILD/$PKG"
DIST="$ROOT/dist"
DB="$ROOT/data/ecdict.db"
FUZZY="$ROOT/data/fuzzy.bin"

[[ -f "$DB" ]] || { echo "缺少词典数据库：$DB" >&2; exit 1; }
[[ -f "$DESKTOP/main.py" ]] || { echo "缺少 desktop/main.py" >&2; exit 1; }
for tool in dpkg-deb python3; do
    command -v "$tool" >/dev/null 2>&1 || { echo "缺少工具：$tool" >&2; exit 1; }
done

rm -rf "$BUILD"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/lib/enghelper" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/256x256/apps" \
         "$STAGE/usr/share/doc/enghelper" \
         "$STAGE/usr/share/man/man1" \
         "$STAGE/usr/share/enghelper"

echo "==> staging application"
install -m 0644 "$DESKTOP/main.py" "$STAGE/usr/lib/enghelper/main.py"
cp -a "$DESKTOP/enghelper" "$STAGE/usr/lib/enghelper/enghelper"
find "$STAGE/usr/lib/enghelper" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$STAGE/usr/lib/enghelper" -type f -name '*.pyc' -delete
install -m 0755 "$DESKTOP/packaging/enghelper" "$STAGE/usr/bin/enghelper"

echo "==> icon and desktop entry"
install -m 0644 "$DESKTOP/enghelper/ui/enghelper.png" \
    "$STAGE/usr/share/icons/hicolor/256x256/apps/enghelper.png"
install -m 0644 "$DESKTOP/packaging/enghelper.desktop" "$STAGE/usr/share/applications/enghelper.desktop"

echo "==> dictionary (this may take a moment)"
install -m 0644 "$DB" "$STAGE/usr/share/enghelper/ecdict.db"

if [[ ! -f "$FUZZY" || "$FUZZY" -ot "$DB" ]]; then
    echo "==> building fuzzy lookup index"
    python3 "$ROOT/scripts/build_fuzzy_index.py"
fi
install -m 0644 "$FUZZY" "$STAGE/usr/share/enghelper/fuzzy.bin"

MODEL_DIR="$ROOT/data/ocr/ppocr"
if [[ -f "$MODEL_DIR/det.onnx" && -f "$MODEL_DIR/rec.onnx" && -f "$MODEL_DIR/ppocr_keys.txt" ]]; then
    echo "==> local handwriting model"
    install -d "$STAGE/usr/share/enghelper/ocr/ppocr"
    install -m 0644 "$MODEL_DIR/det.onnx" "$MODEL_DIR/rec.onnx" \
        "$MODEL_DIR/ppocr_keys.txt" "$MODEL_DIR/meta.json" \
        "$STAGE/usr/share/enghelper/ocr/ppocr/"
else
    echo "warning: local OCR model missing; the DEB will ship without handwriting recognition" >&2
fi

PHRASE_DIR="$ROOT/data/phrases"
if [[ ! -f "$PHRASE_DIR/phrases.json" && -f "$ROOT/data/vault/phrases-extra.tsv" ]]; then
    echo "==> generating phrase index"
    python3 "$ROOT/scripts/build_phrase_index.py"
fi
if [[ -f "$PHRASE_DIR/phrases.json" && -f "$PHRASE_DIR/lemmas.json" ]]; then
    echo "==> phrase index"
    install -d "$STAGE/usr/share/enghelper/phrases"
    install -m 0644 "$PHRASE_DIR/phrases.json" "$PHRASE_DIR/lemmas.json" \
        "$STAGE/usr/share/enghelper/phrases/"
else
    echo "warning: phrase index missing; the DEB will ship without OCR phrase candidates" >&2
fi

echo "==> docs"
install -m 0644 "$ROOT/README.md" "$STAGE/usr/share/doc/enghelper/README.md"
install -m 0644 "$ROOT/DATA.md" "$STAGE/usr/share/doc/enghelper/DATA.md"
install -m 0644 "$DESKTOP/config.example.json" "$STAGE/usr/share/doc/enghelper/config.example.json"
install -m 0644 "$DESKTOP/packaging/copyright" "$STAGE/usr/share/doc/enghelper/copyright"
gzip -9 -n -c "$DESKTOP/packaging/changelog" > "$STAGE/usr/share/doc/enghelper/changelog.Debian.gz"
chmod 0644 "$STAGE/usr/share/doc/enghelper/changelog.Debian.gz"
gzip -9 -n -c "$DESKTOP/packaging/enghelper.1" > "$STAGE/usr/share/man/man1/enghelper.1.gz"
chmod 0644 "$STAGE/usr/share/man/man1/enghelper.1.gz"

echo "==> maintainer scripts"
install -m 0755 "$DESKTOP/packaging/postinst" "$STAGE/DEBIAN/postinst"
install -m 0755 "$DESKTOP/packaging/postrm" "$STAGE/DEBIAN/postrm"

# Sources in a developer checkout are often mode 0600; package payload must be
# world-readable or the application cannot import it when run as a normal user.
find "$STAGE/usr" -type d -exec chmod 0755 {} +
find "$STAGE/usr" -type f -exec chmod 0644 {} +
chmod 0755 "$STAGE/usr/bin/enghelper"

INSTALLED_SIZE="$(du -sk "$STAGE/usr" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<EOF
Package: enghelper
Version: $VERSION
Section: education
Priority: optional
Architecture: $ARCH
Installed-Size: $INSTALLED_SIZE
Maintainer: EngHelper <enghelper@example.com>
Depends: python3 (>= 3.10), python3-pyqt6, python3-requests, python3-pil, python3-numpy, libxcb-cursor0
Recommends: python3-onnxruntime, fonts-noto-cjk
Description: offline-first English study helper with AI and OCR
 EngHelper combines a 770k-entry offline ECDICT dictionary, AI sentence
 translation, handwriting OCR word extraction and personal wordbooks in a
 PyQt6 desktop application.
 .
 It can optionally sync wordbooks across devices through a self-hosted
 server; internet sync is disabled by default.
EOF
chmod 0644 "$STAGE/DEBIAN/control"

# dpkg-deb does not generate md5sums by itself.
(
    cd "$STAGE"
    find usr -type f -print0 | sort -z | xargs -0 md5sum
) > "$STAGE/DEBIAN/md5sums"
chmod 0644 "$STAGE/DEBIAN/md5sums"

mkdir -p "$DIST"
echo "==> packing $PKG.deb"
dpkg-deb --build --root-owner-group -Zxz "$STAGE" "$DIST/$PKG.deb"

echo
dpkg-deb --info "$DIST/$PKG.deb" | sed -n '1,18p'
ls -lh "$DIST/$PKG.deb"
echo "install with: sudo apt install ./$PKG.deb"
