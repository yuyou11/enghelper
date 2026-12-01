#!/usr/bin/env bash
# Renew the public Let's Encrypt certificate for stushark.cn / www.stushark.cn.
#
# lego uses TLS-ALPN-01, which needs port 443, so nginx and the sync backend are
# stopped for the few seconds the validation takes.  The timer checks daily;
# the certificate itself is only renewed inside the last 30 days.
set -euo pipefail

LEGO=/usr/bin/lego
LEGO_PATH=/etc/lego
EMAIL=admin@stushark.cn
CERT="$LEGO_PATH/certificates/stushark.cn.crt"
LOCK=/run/enghelper-cert-renew.lock

exec 9>"$LOCK"
flock -n 9 || { echo "certificate renewal already running"; exit 0; }

if openssl x509 -checkend $((30 * 86400)) -noout -in "$CERT"; then
    echo "certificate is valid for more than 30 days; nothing to do"
    exit 0
fi

restore() {
    systemctl start enghelper-sync
    systemctl start nginx
}
trap restore EXIT

systemctl stop nginx
systemctl stop enghelper-sync

"$LEGO" --accept-tos --email "$EMAIL" --path "$LEGO_PATH" renew --days 30
