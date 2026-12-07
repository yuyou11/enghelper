#!/usr/bin/env bash
# Build the EngHelper Android APK without Gradle (aapt2 + javac + d8 + apksigner).
#
# The APK bundles the PP-OCRv6_tiny ONNX models (mobile/assets/ppocr) and
# onnxruntime-android (fetched from the Aliyun Maven mirror on first build).
set -euo pipefail

MOBILE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd "$MOBILE/.." && pwd)"
ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
# Allow pinning, but fall back to whatever build-tools / platform the SDK has
# (CI images often ship a newer point release than the project's default).
PLATFORM="${ANDROID_PLATFORM:-$(ls -d "$ANDROID_HOME"/platforms/android-* 2>/dev/null | sort -V | tail -1)/android.jar}"
BT="${ANDROID_BUILD_TOOLS:-$(ls -d "$ANDROID_HOME"/build-tools/* 2>/dev/null | sort -V | tail -1)}"
# 版本号唯一来源：仓库根目录的 version.json（见 docs/versioning.md）。
VERSION_FILE="$ROOT/version.json"
[[ -f "$VERSION_FILE" ]] || { echo "缺少 $VERSION_FILE（版本号唯一来源）" >&2; exit 1; }
version_field() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]][sys.argv[3]])' \
        "$VERSION_FILE" "$1" "$2"
}
VERSION_NAME="${VERSION_NAME:-$(version_field mobile name)}"
VERSION_CODE="${VERSION_CODE:-$(version_field mobile code)}"
VARIANT="${VARIANT:-student}"
DEV=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dev) DEV=1; shift ;;
        --variant) VARIANT="${2:?--variant 需要参数}"; shift 2 ;;
        --name) VERSION_NAME="${2:?--name 需要参数}"; shift 2 ;;
        --code) VERSION_CODE="${2:?--code 需要参数}"; shift 2 ;;
        -h|--help)
            cat <<'USAGE'
用法: bash mobile/scripts/build_apk.sh [--dev] [--variant student|teacher]
                                       [--name X.Y.Z] [--code N]

版本号默认读取仓库根目录 version.json 的 mobile.name / mobile.code。
  --dev      版本名追加 -dev.<时间戳>，只给自己手机测试，不发布。
环境变量 VERSION_NAME / VERSION_CODE / VARIANT / ABIS 仍然可用。
USAGE
            exit 0 ;;
        *) echo "未知参数：$1" >&2; exit 2 ;;
    esac
done
if [[ "$DEV" == "1" ]]; then
    VERSION_NAME="${VERSION_NAME}-dev.$(date +%Y%m%d%H%M)"
fi
ORT_VERSION="${ORT_VERSION:-1.32.0}"
ABIS="${ABIS:-arm64-v8a x86_64}"
BUILD="$ROOT/mobile/build"
KEYSTORE="$ROOT/mobile/keystore/enghelper.jks"
PASSWORD_FILE="$ROOT/mobile/keystore/password.txt"
DIST="$ROOT/dist"
ORT_CACHE="$ROOT/mobile/.cache/onnxruntime-$ORT_VERSION"
ORT_AAR="$ROOT/mobile/.cache/onnxruntime-android-$ORT_VERSION.aar"

case "$VARIANT" in
    student)
        APP_LABEL="EngHelper"
        APK_NAME="EngHelper-$VERSION_NAME"
        ;;
    teacher)
        # Teacher edition: no check-in (打卡) feature.  A separate package id
        # lets it coexist with the student build on the same phone.
        APP_LABEL="EngHelper 教师版"
        APK_NAME="EngHelper-Teacher-$VERSION_NAME"
        ;;
    *)
        echo "VARIANT 只能是 student 或 teacher（当前：$VARIANT）" >&2
        exit 1
        ;;
esac

for tool in aapt2 d8 zipalign apksigner; do
    [[ -x "$BT/$tool" ]] || { echo "缺少 $BT/$tool" >&2; exit 1; }
done
[[ -f "$PLATFORM" ]] || { echo "缺少 $PLATFORM" >&2; exit 1; }
[[ -f "$KEYSTORE" ]] || { echo "缺少签名密钥：$KEYSTORE（先运行 mobile/scripts/make_keystore.sh）" >&2; exit 1; }
[[ -f "$ROOT/mobile/www/index.html" ]] || { echo "缺少 mobile/www/index.html" >&2; exit 1; }
if [[ ! -f "$ROOT/mobile/www/dict/meta.json" ]]; then
    echo "==> 生成移动端离线词典"
    python3 "$MOBILE/scripts/build_mobile_dict.py"
fi

FUZZY_INDEX="$ROOT/mobile/www/fuzzy.bin"
FUZZY_NEEDED=0
[[ -f "$FUZZY_INDEX" ]] || FUZZY_NEEDED=1
if [[ "$FUZZY_NEEDED" == "0" ]]; then
    if find "$ROOT/mobile/www/dict" -name '*.json' -newer "$FUZZY_INDEX" -print -quit | grep -q .; then
        FUZZY_NEEDED=1
    fi
    if [[ "$MOBILE/scripts/build_fuzzy_index.py" -nt "$FUZZY_INDEX" ]]; then
        FUZZY_NEEDED=1
    fi
fi
if [[ "$FUZZY_NEEDED" == "1" ]]; then
    echo "==> 生成模糊匹配索引"
    python3 "$MOBILE/scripts/build_fuzzy_index.py"
fi

if [[ -f "$ROOT/data/vault/phrases-extra.tsv" ]]; then
    echo "==> 生成 OCR 词组匹配索引"
    python3 "$ROOT/scripts/build_phrase_index.py"
elif [[ ! -f "$ROOT/data/phrases/phrases.json" ]]; then
    echo "提示：未生成 OCR 词组索引（缺 data/vault/phrases-extra.tsv），本次 APK 不含词组候选" >&2
fi

# 词组索引是共享生成物（data/phrases）；APK 的 assets 只包含 mobile/www，
# 所以打包前复制进去（与桌面端读同一份文件）。
if [[ -f "$ROOT/data/phrases/phrases.json" ]]; then
    echo "==> 复制词组索引到 mobile/www"
    cp "$ROOT/data/phrases/phrases.json" "$ROOT/data/phrases/lemmas.json" "$ROOT/mobile/www/"
fi

if [[ ! -f "$ORT_CACHE/classes.jar" ]]; then
    echo "==> fetching onnxruntime-android $ORT_VERSION"
    mkdir -p "$ROOT/mobile/.cache" "$ORT_CACHE"
    if [[ ! -f "$ORT_AAR" ]]; then
        curl -fsSL -o "$ORT_AAR" \
            "https://maven.aliyun.com/repository/central/com/microsoft/onnxruntime/onnxruntime-android/$ORT_VERSION/onnxruntime-android-$ORT_VERSION.aar"
    fi
    unzip -o -q "$ORT_AAR" classes.jar 'jni/arm64-v8a/*' 'jni/x86_64/*' -d "$ORT_CACHE"
fi

rm -rf "$BUILD"
mkdir -p "$BUILD/gen" "$BUILD/classes" "$BUILD/dex" "$BUILD/assets" "$BUILD/res" "$DIST"

echo "==> staging assets (web UI + PP-OCRv6 models, variant: $VARIANT)"
cp -a "$ROOT/mobile/www/." "$BUILD/assets/"
printf 'window.ENGHELPER_VARIANT = "%s";\ndocument.documentElement.classList.add("variant-%s");\n' \
    "$VARIANT" "$VARIANT" > "$BUILD/assets/variant.js"
if [[ -d "$ROOT/mobile/assets/ppocr" ]]; then
    cp -a "$ROOT/mobile/assets/ppocr" "$BUILD/assets/ppocr"
else
    echo "缺少 PP-OCRv6 模型：$ROOT/mobile/assets/ppocr" >&2
    exit 1
fi

echo "==> staging resources"
cp -a "$ROOT/mobile/android/res/." "$BUILD/res/"
if [[ "$VARIANT" == "teacher" ]]; then
    sed -i "s|<string name=\"app_name\">EngHelper</string>|<string name=\"app_name\">$APP_LABEL</string>|" \
        "$BUILD/res/values/strings.xml"
fi

echo "==> compiling resources"
"$BT/aapt2" compile --dir "$BUILD/res" -o "$BUILD/res.zip"

echo "==> staging manifest"
cp "$ROOT/mobile/android/AndroidManifest.xml" "$BUILD/AndroidManifest.xml"
LINK_ARGS=()
if [[ "$VARIANT" == "teacher" ]]; then
    # Keep the Java/R package (javac sources and generated R.class) at
    # com.enghelper.app while the installed app gets its own package id.
    sed -i 's|package="com.enghelper.app"|package="com.enghelper.app.teacher"|' \
        "$BUILD/AndroidManifest.xml"
    sed -i 's|android:name=".MainActivity"|android:name="com.enghelper.app.MainActivity"|' \
        "$BUILD/AndroidManifest.xml"
    LINK_ARGS+=(--custom-package com.enghelper.app)
fi

echo "==> linking resources + assets"
"$BT/aapt2" link \
    -o "$BUILD/base.apk" \
    -I "$PLATFORM" \
    --manifest "$BUILD/AndroidManifest.xml" \
    -A "$BUILD/assets" \
    -R "$BUILD/res.zip" \
    --java "$BUILD/gen" \
    --min-sdk-version 29 \
    --target-sdk-version 34 \
    --version-code "$VERSION_CODE" \
    --version-name "$VERSION_NAME" \
    "${LINK_ARGS[@]}" \
    --auto-add-overlay

echo "==> compiling Java"
find "$ROOT/mobile/android/src" "$BUILD/gen" -name '*.java' > "$BUILD/sources.txt"
javac -encoding UTF-8 -source 17 -target 17 -Xlint:-options \
    -classpath "$PLATFORM:$ORT_CACHE/classes.jar" -d "$BUILD/classes" @"$BUILD/sources.txt"

echo "==> dexing"
find "$BUILD/classes" -name '*.class' > "$BUILD/classes.txt"
"$BT/d8" --release --min-api 29 --lib "$PLATFORM" --output "$BUILD/dex" \
    @"$BUILD/classes.txt" "$ORT_CACHE/classes.jar"
(cd "$BUILD/dex" && zip -q "$BUILD/base.apk" classes.dex)

echo "==> packaging onnxruntime native libraries ($ABIS)"
for abi in $ABIS; do
    mkdir -p "$BUILD/lib/$abi"
    cp "$ORT_CACHE"/jni/"$abi"/*.so "$BUILD/lib/$abi/"
done
(cd "$BUILD" && zip -q -r "$BUILD/base.apk" lib)

echo "==> aligning + signing"
"$BT/zipalign" -f 4 "$BUILD/base.apk" "$BUILD/aligned.apk"
PASSWORD="$(cat "$PASSWORD_FILE")"
"$BT/apksigner" sign \
    --ks "$KEYSTORE" --ks-key-alias enghelper \
    --ks-pass "pass:$PASSWORD" --key-pass "pass:$PASSWORD" \
    --v2-signing-enabled true --v3-signing-enabled true \
    --out "$DIST/$APK_NAME.apk" \
    "$BUILD/aligned.apk"

"$BT/apksigner" verify --print-certs "$DIST/$APK_NAME.apk" >/dev/null
"$BT/aapt2" dump badging "$DIST/$APK_NAME.apk" | head -3
ls -lh "$DIST/$APK_NAME.apk"
echo "==> 完成：dist/$APK_NAME.apk（versionName $VERSION_NAME，versionCode $VERSION_CODE）"
