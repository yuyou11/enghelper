#!/usr/bin/env bash
# Build (do not install) the EngHelper RPM.
#
#   bash desktop/scripts/build_rpm.sh
#   sudo dnf install ./dist/enghelper-<version>-1.fc45.x86_64.rpm
#
# rpmbuild gets a private _topdir under build/rpm, so nothing is written to
# ~/.rpmbuild.  The source tarball contains the Python sources, the native
# KWindowShadow shim sources and the read-only dictionary/OCR payload.
set -euo pipefail

DESKTOP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd "$DESKTOP/.." && pwd)"
VERSION="$(cd "$DESKTOP" && PYTHONPATH="$DESKTOP" python3 -c 'from enghelper import __version__; print(__version__)')"
TOP="$DESKTOP/build/rpm"
NAME="enghelper"

for tool in rpmbuild zstd python3; do
    command -v "$tool" >/dev/null 2>&1 || { echo "缺少工具：$tool" >&2; exit 1; }
done
[[ -f "$ROOT/data/ecdict.db" ]] || { echo "缺少词典数据库：$ROOT/data/ecdict.db" >&2; exit 1; }
[[ -f "$DESKTOP/native/CMakeLists.txt" ]] || { echo "缺少 desktop/native/CMakeLists.txt" >&2; exit 1; }

rm -rf "$TOP"
mkdir -p "$TOP"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS,tmp} "$TOP/stage"
STAGE="$TOP/stage/$NAME-$VERSION"
mkdir -p "$STAGE"

echo "==> staging $NAME-$VERSION"
cp -a "$DESKTOP/main.py" "$ROOT/README.md" "$ROOT/DATA.md" "$DESKTOP/config.example.json" \
      "$DESKTOP/enghelper" "$DESKTOP/native" "$DESKTOP/packaging" "$STAGE/"
rm -rf "$STAGE/enghelper/__pycache__" "$STAGE/native/build"
find "$STAGE" -name '*.pyc' -delete
mkdir -p "$STAGE/data"
cp -a "$ROOT/data/ecdict.db" "$STAGE/data/"
if [[ ! -f "$ROOT/data/fuzzy.bin" || "$ROOT/data/fuzzy.bin" -ot "$ROOT/data/ecdict.db" ]]; then
    echo "==> building fuzzy lookup index"
    python3 "$ROOT/scripts/build_fuzzy_index.py"
fi
cp -a "$ROOT/data/fuzzy.bin" "$STAGE/data/"
mkdir -p "$STAGE/data/ocr/ppocr"
cp -a "$ROOT/data/ocr/ppocr/det.onnx" "$ROOT/data/ocr/ppocr/rec.onnx" \
      "$ROOT/data/ocr/ppocr/ppocr_keys.txt" "$ROOT/data/ocr/ppocr/meta.json" \
      "$STAGE/data/ocr/ppocr/"

RPM_DEFINES=()
if [[ -f "$ROOT/data/phrases/phrases.json" && -f "$ROOT/data/phrases/lemmas.json" ]]; then
    echo "==> staging phrase index"
    mkdir -p "$STAGE/data/phrases"
    cp -a "$ROOT/data/phrases/phrases.json" "$ROOT/data/phrases/lemmas.json" \
          "$STAGE/data/phrases/"
    RPM_DEFINES+=(--define "with_phrases 1")
else
    echo "warning: data/phrases 未生成（先运行 python3 scripts/build_phrase_index.py）；RPM 不含词组候选" >&2
fi

echo "==> packing source tarball (zstd)"
tar -C "$TOP/stage" -cf - "$NAME-$VERSION" | zstd -T0 -3 -q -o "$TOP/SOURCES/$NAME-$VERSION.tar.zst"

echo "==> rpmbuild"
rpmbuild -bb \
    --define "_topdir $TOP" \
    --define "_sourcedir $TOP/SOURCES" \
    --define "_tmppath $TOP/tmp" \
    --define "debug_package %{nil}" \
    "${RPM_DEFINES[@]}" \
    "$DESKTOP/packaging/enghelper.spec"

mkdir -p "$ROOT/dist"
cp -v "$TOP"/RPMS/*/"$NAME"-"$VERSION"-*.rpm "$ROOT/dist/"
echo "==> done: $ROOT/dist"
ls -lh "$ROOT/dist"/*.rpm
