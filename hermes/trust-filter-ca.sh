#!/usr/bin/env bash
# =====================================================================
# Make voice-note transcription work behind a filtered (kosher) internet
# line such as Rimon, whose Netspark filter opens TLS to inspect it and
# re-signs api.groq.com with its own root certificate. Without this the
# bot refuses the connection and every voice note comes back as
# "[voice message could not be transcribed]".
#
# Safe anywhere: it acts only when the certificate it gets for
# api.groq.com was issued by Netspark; on a clean line it does nothing.
# It trusts the filter's own root (the same one the filtered line already
# installs in Windows), and points the gateway service at the system CA
# store, since Python's httpx otherwise uses its bundled certifi list.
#
#   bash ~/chat/hermes/trust-filter-ca.sh && systemctl --user restart hermes-gateway
# =====================================================================
set -euo pipefail
HOST="${1:-api.groq.com}"
DEST=/usr/local/share/ca-certificates/netspark-filter-root.crt
BUNDLE=/etc/ssl/certs/ca-certificates.crt

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo | timeout 15 openssl s_client -connect "$HOST:443" -servername "$HOST" -showcerts 2>/dev/null \
  | awk -v d="$tmp" '/BEGIN CERT/{c++; on=1} on{print > (d "/c" c ".pem")} /END CERT/{on=0}' || true

root=""
for f in "$tmp"/c*.pem; do
  [ -f "$f" ] || continue
  [ "$(openssl x509 -in "$f" -noout -subject_hash)" = "$(openssl x509 -in "$f" -noout -issuer_hash)" ] && root="$f"
done
if [ -z "$root" ] || ! openssl x509 -in "$root" -noout -subject | grep -qi netspark; then
  echo "==> $HOST is not re-signed by a Netspark filter — nothing to do."
  exit 0
fi

echo "==> filter detected: $(openssl x509 -in "$root" -noout -subject)"
openssl x509 -in "$root" -noout -fingerprint -sha1
sudo cp "$root" "$DEST"
sudo update-ca-certificates >/dev/null

mkdir -p "$HOME/.config/systemd/user/hermes-gateway.service.d"
cat > "$HOME/.config/systemd/user/hermes-gateway.service.d/ca.conf" <<UNIT
[Service]
# Trust the system CA store (it includes the filter root) — see trust-filter-ca.sh
Environment=SSL_CERT_FILE=$BUNDLE
Environment=REQUESTS_CA_BUNDLE=$BUNDLE
Environment=NODE_EXTRA_CA_CERTS=$BUNDLE
UNIT
systemctl --user daemon-reload 2>/dev/null || true

code="$(curl -s -m 15 -o /dev/null -w '%{http_code}' "https://$HOST/" || true)"
echo "✅ trusted. https://$HOST now answers HTTP $code — restart: systemctl --user restart hermes-gateway"
