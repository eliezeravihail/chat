#!/usr/bin/env bash
# =====================================================================
# Local fixes on top of the pip-installed hermes-agent (0.19.0) that the
# bot needs to work. Idempotent: safe to re-run, and MUST be re-run after
# every `pip install --upgrade hermes-agent` (an upgrade overwrites them).
# The changes are in hermes_patches.py; install_patches.py builds them on a
# copy, runs selftest.py there and installs only if it passes. To check without
# changing anything:  ~/hermes-env/bin/python install_patches.py <site-packages> --check
# setup-hermes-vm.sh calls this script; restart the gateway afterwards:
#   bash ~/chat/hermes/patch-hermes.sh && systemctl --user restart hermes-gateway
#
#   1. WhatsApp messaging deps missing from the wheel (aiohttp & co). Without
#      them the gateway can't hold the session after the QR scan and WhatsApp
#      drops the linked device a few minutes later.
#   2. scripts/whatsapp-bridge is missing from the wheel ("Bridge script not
#      found"). Copied from the matching source tag + `npm ci`.
#   3. Audio clips that WhatsApp sends without the voice-note (ptt) flag were
#      typed AUDIO and never transcribed; the model then looped "let me check
#      the audio file…". Patched so every audio clip is transcribed.
#   4. HY4-flash sometimes ends its reasoning with an orphan "</think:abc123>"
#      (no opening tag, hash suffix) that Hermes doesn't recognise, so the
#      draft + the answer were both sent to WhatsApp. Patched to drop
#      everything before such a tag.
#   5. Groq transcription ignored stt.language and stt.groq.model, so Whisper
#      guessed the language (often wrong for Hebrew) and always used turbo.
#      Patched to pass the configured language (default he) and model.
#   6. Argue guard in shadow mode (aharon_guard.py): replies with suspicious
#      words go to a judge model in the background; only labels are logged
#      to ~/.hermes/logs/guard.log. AHARON_GUARD=off in ~/.hermes/.env stops it.
#   7. Two helpers (aharon_souls.py): /אהרון or /יוסף switches the SOUL for
#      that chat only, keeping the history. Yosef reads ~/.hermes/souls/yosef.md.
#   8. Documents (aharon_docs.py): Hermes told the tool-less model to extract
#      a PDF itself; DeepSeek returned nothing and the fallback models answered
#      with garbage. Now PDF/DOCX text is inlined (Hebrew order fixed), and a
#      document that can't be read gets an automatic reply, never the model.
#   9. WhatsApp groups (aharon_groups.py): in a group allowed by
#      whatsapp.group_allow_from, every member can address the bot (tag, reply
#      or name), and the messages not addressed to it are kept as context
#      for the next time it is addressed (stock Hermes drops them). Aharon
#      and Yosef both live there, each in its own session: a message goes to
#      the helpers it names, replies start with the helper's name, and each
#      sees what the other said. Who a message is for: @כולם = both; a reply
#      to a helper's message = that helper; the rest, replies to people too,
#      is read in context by a free router model (Groq gpt-oss-120b); if it
#      fails or takes over a second, names decide. Every group message must
#      reach the router: set whatsapp.require_mention: false.
#  10. The WhatsApp bridge scanned all lid-mapping files at startup into an
#      unused map; with ~60,000 of them it missed the 15s startup limit and
#      the bot stayed offline. The scan is removed; the files are untouched.
#  11. QR pairing closed its connection 2 seconds after linking, before the
#      phone finished its first sync; it now stays connected for 90 seconds.
# =====================================================================
set -euo pipefail
VENV="${VENV:-$HOME/hermes-env}"
PY="$VENV/bin/python"
SP="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
BRIDGE_TAG="${HERMES_BRIDGE_TAG:-v2026.7.20}"   # source tag matching hermes-agent 0.19.0

echo "==> patch 1: messaging deps"
"$VENV/bin/pip" install -q "aiohttp==3.14.1" "brotlicffi==1.2.0.1" "qrcode==7.4.2"
# document reading (patch 8)
"$VENV/bin/pip" install -q "pymupdf==1.26.3" "python-docx==1.2.0" "python-bidi==0.6.6"

echo "==> patch 2: WhatsApp bridge"
BR="$SP/scripts/whatsapp-bridge"
if [ ! -f "$BR/bridge.js" ]; then
  SRC="$HOME/src/hermes-agent"
  if [ ! -d "$SRC/scripts/whatsapp-bridge" ]; then
    rm -rf "$SRC"; mkdir -p "$(dirname "$SRC")"
    git clone -q --depth 1 --branch "$BRIDGE_TAG" --filter=blob:none --sparse \
      https://github.com/NousResearch/hermes-agent.git "$SRC"
    git -C "$SRC" sparse-checkout set scripts/whatsapp-bridge
  fi
  mkdir -p "$SP/scripts"
  cp -r "$SRC/scripts/whatsapp-bridge" "$SP/scripts/"
fi
if [ ! -d "$BR/node_modules" ]; then
  NODE_BIN="$HOME/.hermes/node/bin"
  [ -x "$NODE_BIN/npm" ] && export PATH="$NODE_BIN:$PATH"
  (cd "$BR" && npm ci --omit=dev --silent)
fi

echo "==> patches 3-11: built and tested on a copy, then installed"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$PY" "$HERE/install_patches.py" "$SP"
echo "✅ patches applied — restart: systemctl --user restart hermes-gateway"
