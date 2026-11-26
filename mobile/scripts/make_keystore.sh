#!/usr/bin/env bash
# Create the release signing key once; keep it to sign future updates.
set -euo pipefail
MOBILE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="$MOBILE/keystore"
mkdir -p "$DIR"
[[ -f "$DIR/enghelper.jks" ]] && { echo "keystore 已存在：$DIR/enghelper.jks"; exit 0; }
PASSWORD="$(head -c 24 /dev/urandom | base64 | tr -d '/+=' | head -c 20)"
printf '%s' "$PASSWORD" > "$DIR/password.txt"
keytool -genkeypair -v \
    -keystore "$DIR/enghelper.jks" -alias enghelper \
    -keyalg RSA -keysize 2048 -validity 36500 \
    -storetype PKCS12 \
    -storepass "$PASSWORD" -keypass "$PASSWORD" \
    -dname "CN=EngHelper, OU=Personal, O=EngHelper, C=CN" >/dev/null
chmod 600 "$DIR/enghelper.jks" "$DIR/password.txt"
echo "已生成签名密钥：$DIR/enghelper.jks"
