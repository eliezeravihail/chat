#!/usr/bin/env bash
# =====================================================================
# Copy the helpers' instructions from this repo into the encrypted store:
#   SOUL.md   -> ~/.hermes/SOUL.md           Aharon
#   YOSEF.md  -> ~/.hermes/souls/yosef.md    Yosef, the default helper
#   TORANI.md -> ~/.hermes/souls/torani.md   Torani (only in TORANI_GROUPS)
# Takes effect from the next message, without a restart.
#
#   bash ~/chat/hermes/install-souls.sh
#
# A missing file stops it before anything is copied: without yosef.md a new
# chat would silently run Aharon's instructions on Yosef's model.
# =====================================================================
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HH="${HERMES_HOME:-$HOME/.hermes}"

for f in SOUL.md YOSEF.md TORANI.md; do
  [ -s "$REPO/$f" ] || { echo "$REPO/$f is missing or empty: nothing was copied" >&2; exit 1; }
done
install -d -m 700 "$HH/souls"
put() {  # written aside and moved, so the running bot never reads half a file
  install -m 600 "$REPO/$1" "$HH/$2.new"
  mv -f "$HH/$2.new" "$HH/$2"
}
put SOUL.md SOUL.md
put YOSEF.md souls/yosef.md
put TORANI.md souls/torani.md
echo "    instructions installed: Aharon, Yosef, Torani"
