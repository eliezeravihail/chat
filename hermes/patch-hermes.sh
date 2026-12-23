#!/usr/bin/env bash
# =====================================================================
# Local fixes on top of the pip-installed hermes-agent (0.19.0) that the
# bot needs to work. Idempotent: safe to re-run, and MUST be re-run after
# every reinstall of hermes-agent (it overwrites them). The version they were
# written for is in HERMES_VERSION; on another one this stops, changing nothing.
# The changes are in hermes_patches.py; install_patches.py builds them on a
# copy, tests it there and installs only if it passes. To see what would change,
# without changing anything:
#   ~/hermes-env/bin/python -X utf8 hermes/install_patches.py <site-packages> --check
# setup-hermes-vm.sh calls it; restart the gateway afterwards:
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
#  12. Torani, a third helper (souls/torani.md), lives alone in the groups
#      listed in TORANI_GROUPS (~/.hermes/.env), and only there. It is the
#      only helper with the Sefaria tools (plugin hermes/sefaria, toolset
#      "sefaria"): aharon_souls.toolsets_for() turns them on for Torani and
#      off for everyone else. /model in its group changes only Torani.
#      sefaria_pdf builds a Hebrew source sheet (pymupdf + David Libre font)
#      and the reply sends it with a MEDIA: line.
#      torani_study (hermes/sefaria/study.py) keeps the stage, sources,
#      questions and answers of the chat's study. Every turn gets that state and
#      the rules of its stage only (torani-skills/*.md, installed to
#      ~/.hermes/souls/torani-skills/); /new clears it.
#  13. Model comparison (aharon_compare.py): until ten picks, one private chat
#      gets two unnamed replies and picks the better one. Off unless started.
#  14. Hebrew replies (aharon_hebrew.py): when Aharon or Yosef answers someone
#      who writes Hebrew in another language, the reply is not sent; the same
#      model is asked again, and the Hebrew reply is sent and saved instead.
# =====================================================================
set -euo pipefail
VENV="${VENV:-$HOME/hermes-env}"
PY="$VENV/bin/python"
SP="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
BRIDGE_TAG="${HERMES_BRIDGE_TAG:-v2026.7.20}"   # source tag matching hermes-agent 0.19.0

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WANT="$(cat "$HERE/HERMES_VERSION")"
HAVE="$("$PY" -c 'import importlib.metadata as m; print(m.version("hermes-agent"))')"
if [ "$HAVE" != "$WANT" ]; then
  echo "hermes-agent $HAVE is installed, but the patches are for $WANT. Nothing was changed. Run:" >&2
  echo "  $VENV/bin/pip install hermes-agent==$WANT && bash $HERE/patch-hermes.sh" >&2
  exit 1
fi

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

echo "==> Hebrew font for Torani's source sheets (David Libre, SIL OFL)"
FONTS="$SP/plugins/sefaria/fonts"
mkdir -p "$FONTS"
for f in DavidLibre-Regular.ttf DavidLibre-Bold.ttf OFL.txt; do
  [ -s "$FONTS/$f" ] || curl -fsSL -o "$FONTS/$f" "https://raw.githubusercontent.com/google/fonts/main/ofl/davidlibre/$f"
done

echo "==> Torani's stage rules"
SKILLS_SRC="$HERE/../torani-skills"
install -d -m 700 "$HOME/.hermes/souls/torani-skills"
install -m 600 "$SKILLS_SRC"/*.md "$HOME/.hermes/souls/torani-skills/"

echo "==> patches 3-14: built and tested on a copy, then installed"
"$PY" -X utf8 "$HERE/install_patches.py" "$SP"
echo "✅ patches applied — restart: systemctl --user restart hermes-gateway"
