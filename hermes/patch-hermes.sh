#!/usr/bin/env bash
# =====================================================================
# Local fixes on top of the pip-installed hermes-agent (0.19.0) that the
# bot needs to work. Idempotent: safe to re-run, and MUST be re-run after
# every `pip install --upgrade hermes-agent` (an upgrade overwrites them).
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
#  13. Model comparison (aharon_compare.py): for ten messages one private chat
#      gets two unnamed replies and picks the better one. Off unless started.
# =====================================================================
set -euo pipefail
VENV="${VENV:-$HOME/hermes-env}"
PY="$VENV/bin/python"
SP="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
BRIDGE_TAG="${HERMES_BRIDGE_TAG:-v2026.7.20}"   # source tag matching hermes-agent 0.19.0

echo "==> patch 1/4 messaging deps"
"$VENV/bin/pip" install -q "aiohttp==3.14.1" "brotlicffi==1.2.0.1" "qrcode==7.4.2"
# document reading (patch 8)
"$VENV/bin/pip" install -q "pymupdf==1.26.3" "python-docx==1.2.0" "python-bidi==0.6.6"

echo "==> patch 2/4 WhatsApp bridge"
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
SKILLS_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../torani-skills" && pwd)"
install -d -m 700 "$HOME/.hermes/souls/torani-skills"
install -m 600 "$SKILLS_SRC"/*.md "$HOME/.hermes/souls/torani-skills/"

echo "==> patch 3-5: audio transcription, orphan think tag, Groq language"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$PY" - "$SP" "$HERE" <<'PYEOF'
import pathlib, sys
sp = pathlib.Path(sys.argv[1])

def patch(rel, old, new, tag):
    p = sp / rel
    s = p.read_text()
    if tag in s:
        print(f"    {rel}: already patched")
        return
    if old not in s:
        sys.exit(f"    {rel}: anchor not found — Hermes changed, re-check this patch by hand")
    orig = p.with_name(p.name + ".orig")
    if not orig.exists():
        orig.write_text(s)
    p.write_text(s.replace(old, new, 1))
    print(f"    {rel}: patched")

patch(
    "plugins/platforms/whatsapp/adapter.py",
    '                elif "audio" in media_type:\n'
    '                    msg_type = MessageType.AUDIO\n',
    '                elif "audio" in media_type:\n'
    '                    # Aharon: transcribe every audio clip, not only ptt voice notes\n'
    '                    msg_type = MessageType.VOICE\n',
    "Aharon: transcribe every audio clip",
)

ANCHOR = "    # 1. Closed tag pairs — case-insensitive"
patch(
    "agent/agent_runtime_helpers.py",
    ANCHOR,
    '    # Aharon: orphan close tag with a suffix (HY4-flash emits "</think:abc123>"\n'
    '    # with no opening tag) — everything before the last such tag is reasoning.\n'
    "    _m = list(re.finditer(r'</(?:think|thinking|reasoning|thought)[^>]*>', content, flags=re.IGNORECASE))\n"
    "    if _m and not re.search(r'<(?:think|thinking|reasoning|thought)[^>/]*>', content[:_m[-1].start()], flags=re.IGNORECASE):\n"
    "        content = content[_m[-1].end():].lstrip()\n"
    + ANCHOR,
    "Aharon: orphan close tag",
)

T = "tools/transcription_tools.py"
patch(
    T,
    "def _transcribe_groq(file_path: str, model_name: str) -> Dict[str, Any]:\n",
    "def _transcribe_groq(file_path: str, model_name: str, language: Optional[str] = None) -> Dict[str, Any]:\n"
    "    # Aharon: groq language — pin the language instead of auto-detect\n",
    "Aharon: groq language",
)
patch(
    T,
    "                    file=audio_file,\n"
    "                    response_format=\"text\",\n"
    "                )\n",
    "                    file=audio_file,\n"
    "                    response_format=\"text\",\n"
    "                    **({\"language\": language} if language else {}),\n"
    "                )\n",
    "**({\"language\": language} if language else {})",
)
patch(
    T,
    "        model_name = model or DEFAULT_GROQ_STT_MODEL\n"
    "        return _transcribe_groq(file_path, model_name)\n",
    "        # Aharon: honour stt.groq.model / stt.groq.language (default Hebrew)\n"
    "        groq_cfg = stt_config.get(\"groq\") or {}\n"
    "        model_name = model or groq_cfg.get(\"model\") or DEFAULT_GROQ_STT_MODEL\n"
    "        language = groq_cfg.get(\"language\") or stt_config.get(\"language\") or \"he\"\n"
    "        return _transcribe_groq(file_path, model_name, language)\n",
    "Aharon: honour stt.groq.model",
)

# WhatsApp rejects outdated clients with 405 "Connection Failure", and the
# version list Baileys downloads from GitHub lags behind. Read the live
# revision from WhatsApp Web itself; fall back to Baileys' list.
patch(
    "scripts/whatsapp-bridge/bridge.js",
    "  const { version } = await fetchLatestBaileysVersion();\n",
    "  // Aharon: live WhatsApp Web version (stale versions get 405)\n"
    "  let version;\n"
    "  try {\n"
    "    const sw = await (await fetch('https://web.whatsapp.com/sw.js', { signal: AbortSignal.timeout(10000) })).text();\n"
    "    const rev = sw.match(/client_revision\\\\?\"?:\\s*(\\d+)/);\n"
    "    if (rev) version = [2, 3000, Number(rev[1])];\n"
    "  } catch {}\n"
    "  if (!version) ({ version } = await fetchLatestBaileysVersion());\n",
    "Aharon: live WhatsApp Web version",
)

# The bridge read every lid-mapping file at startup and again on every
# creds.update, into a map nothing uses. With tens of thousands of files that
# blocks it past the adapter's 15s startup limit, so WhatsApp never connects.
patch(
    "scripts/whatsapp-bridge/bridge.js",
    "let lidToPhone = buildLidMap();\n",
    "// Aharon: no lid map scan at startup (unused, and slow with many files)\n",
    "Aharon: no lid map scan at startup",
)
patch(
    "scripts/whatsapp-bridge/bridge.js",
    "  sock.ev.on('creds.update', () => { saveCreds(); lidToPhone = buildLidMap(); });\n",
    "  // Aharon: no lid map scan on creds.update\n"
    "  sock.ev.on('creds.update', () => { saveCreds(); });\n",
    "Aharon: no lid map scan on creds.update",
)

# Pairing exited 2 seconds after the link opened, while the phone was still
# sending its first sync. The phone then showed the link as failed and
# WhatsApp removed the device (401 device_removed) within a minute.
patch(
    "scripts/whatsapp-bridge/bridge.js",
    "          console.log('✅ Pairing complete. Credentials saved.');\n"
    "        }\n"
    "        // Give Baileys a moment to flush creds, then exit cleanly\n"
    "        setTimeout(() => process.exit(0), 2000);\n",
    "          console.log('✅ Linked. Finishing the sync with the phone, keep WhatsApp open on it (90 seconds)...');\n"
    "        }\n"
    "        // Aharon: stay for the phone's first sync\n"
    "        setTimeout(() => process.exit(0), 90000);\n",
    "Aharon: stay for the phone's first sync",
)

# An ongoing chat reuses the system prompt stored with the session, so a new
# SOUL.md reached only chats started after /new. Treat the stored prompt as
# stale when the current SOUL.md is not in it: the chat keeps its history
# and gets the new SOUL on its next message.
patch(
    "agent/conversation_loop.py",
    "    stored_provider = line_value(\"Provider\")\n"
    "    current_provider = str(getattr(agent, \"provider\", \"\") or \"\").strip()\n"
    "    if stored_provider and current_provider and stored_provider != current_provider:\n"
    "        return False\n"
    "\n"
    "    return True\n",
    "    stored_provider = line_value(\"Provider\")\n"
    "    current_provider = str(getattr(agent, \"provider\", \"\") or \"\").strip()\n"
    "    if stored_provider and current_provider and stored_provider != current_provider:\n"
    "        return False\n"
    "\n"
    "    # Aharon: rebuild when SOUL.md changed\n"
    "    try:\n"
    "        from agent.prompt_builder import load_soul_md\n"
    "        _soul = load_soul_md()\n"
    "        if _soul and _soul not in prompt:\n"
    "            return False\n"
    "    except Exception:\n"
    "        pass\n"
    "\n"
    "    return True\n",
    "Aharon: rebuild when SOUL.md changed",
)

# Privacy: logs are kept on disk, so they record message sizes, never text
# or the sender's display name.
patch(
    "gateway/run.py",
    '        _msg_preview = (event.text or "")[:80].replace("\\n", " ")\n'
    '        _reply_id = getattr(event, "reply_to_message_id", None)\n'
    '        _reply_txt = (getattr(event, "reply_to_text", None) or "")[:80].replace("\\n", " ")\n'
    '        logger.info(\n'
    '            "inbound message: platform=%s user=%s chat=%s msg=%r reply_to_id=%s reply_to_text=%r",\n'
    '            _platform_name, source.user_name or source.user_id or "unknown",\n',
    '        # Aharon: no message text in logs\n'
    '        _msg_preview = f"<{len(event.text or \'\')} chars>"\n'
    '        _reply_id = getattr(event, "reply_to_message_id", None)\n'
    '        _reply_txt = f"<{len(getattr(event, \'reply_to_text\', None) or \'\')} chars>"\n'
    '        logger.info(\n'
    '            "inbound message: platform=%s user=%s chat=%s msg=%s reply_to_id=%s reply_to_text=%s",\n'
    '            _platform_name, source.user_id or "unknown",\n',
    "Aharon: no message text in logs",
)
patch(
    "agent/turn_context.py",
    '    _msg_preview = (_preview_text[:80] + "...") if len(_preview_text) > 80 else _preview_text\n',
    '    _msg_preview = f"<{len(_preview_text)} chars>"  # Aharon: no message text in logs\n',
    "Aharon: no message text in logs",
)

# Argue guard, shadow mode: after each reply, flagged replies go to a judge in
# a background thread and only labels are logged (~/.hermes/logs/guard.log).
# The reply itself is never changed or delayed. Module: hermes/aharon_guard.py.
import shutil
shutil.copy(pathlib.Path(sys.argv[2]) / "aharon_guard.py", sp / "gateway" / "aharon_guard.py")
patch(
    "gateway/run.py",
    '                "response ready: platform=%s chat=%s time=%.1fs api_calls=%d response=%d chars",\n'
    '                _platform_name, source.chat_id or "unknown",\n'
    '                _response_time, _api_calls, _resp_len,\n'
    '            )\n',
    '                "response ready: platform=%s chat=%s time=%.1fs api_calls=%d response=%d chars",\n'
    '                _platform_name, source.chat_id or "unknown",\n'
    '                _response_time, _api_calls, _resp_len,\n'
    '            )\n'
    '            # Aharon: argue guard (shadow) - logs labels only, never changes the reply\n'
    '            try:\n'
    '                from gateway import aharon_guard\n'
    '                _prev_bot = next((m.get("content") for m in reversed(history or [])\n'
    '                                  if m.get("role") == "assistant" and isinstance(m.get("content"), str)), "")\n'
    '                aharon_guard.shadow(source.chat_id, getattr(event, "text", "") or "", _prev_bot or "", response)\n'
    '            except Exception:\n'
    '                pass\n',
    "Aharon: argue guard (shadow)",
)

# Two helpers, Aharon and Yosef: /אהרון or /יוסף picks the SOUL for this chat,
# with the same history. Aharon = ~/.hermes/SOUL.md, Yosef = ~/.hermes/souls/yosef.md.
# Module: hermes/aharon_souls.py.
shutil.copy(pathlib.Path(sys.argv[2]) / "aharon_souls.py", sp / "gateway" / "aharon_souls.py")
patch(
    "gateway/run.py",
    "        # Check for commands\n"
    "        command = event.get_command()\n",
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            _soul_key = self._session_key_for_source(source)\n"
    "            _soul_reply = aharon_souls.maybe_switch(event.text, _soul_key)\n"
    "            if _soul_reply is not None:\n"
    "                self._evict_cached_agent(_soul_key)\n"
    "                return _soul_reply\n"
    "        except Exception:\n"
    "            logger.debug('soul switch failed', exc_info=True)\n"
    "\n"
    "        # Check for commands\n"
    "        command = event.get_command()\n",
    "Aharon: soul switch",
)
patch(
    "agent/system_prompt.py",
    "        _soul_content = _r.load_soul_md(_ctx_len)\n",
    "        # Aharon: per-chat soul (Yosef), falls back to SOUL.md\n"
    "        _soul_content = None\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            _soul_content = aharon_souls.soul_for(agent)\n"
    "        except Exception:\n"
    "            pass\n"
    "        if not _soul_content:\n"
    "            _soul_content = _r.load_soul_md(_ctx_len)\n",
    "Aharon: per-chat soul (Yosef)",
)
patch(
    "agent/conversation_loop.py",
    "        from agent.prompt_builder import load_soul_md\n"
    "        _soul = load_soul_md()\n",
    "        from agent.prompt_builder import load_soul_md\n"
    "        # Aharon: per-chat soul in the rebuild check\n"
    "        _soul = None\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            _soul = aharon_souls.soul_for(agent)\n"
    "        except Exception:\n"
    "            pass\n"
    "        _soul = _soul or load_soul_md()\n",
    "Aharon: per-chat soul in the rebuild check",
)
# The rebuild check above runs only when a chat is loaded from the database. The
# gateway keeps the agent of an active chat in memory with its prompt, so an
# edited SOUL didn't reach a chat in progress. Check on every message.
patch(
    "agent/turn_context.py",
    "    if agent._cached_system_prompt is None:\n"
    "        restore_or_build_system_prompt(",
    "    # Aharon: an edited SOUL reaches a chat in progress\n"
    "    try:\n"
    "        from gateway import aharon_souls\n"
    "        if aharon_souls.outdated(agent):\n"
    "            agent._cached_system_prompt = None\n"
    "    except Exception:\n"
    "        pass\n"
    "    if agent._cached_system_prompt is None:\n"
    "        restore_or_build_system_prompt(",
    "Aharon: an edited SOUL reaches a chat in progress",
)
# Each helper can run on its own model (aharon_souls.MODELS). A /model
# override set in the chat still wins: it is applied after this.
patch(
    "gateway/run.py",
    "        model = _resolve_gateway_model(user_config)\n"
    "        if resolved_session_key:\n"
    "            self._rehydrate_session_model_override(resolved_session_key)\n",
    "        model = _resolve_gateway_model(user_config)\n"
    "        # Aharon: model per helper\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            model = aharon_souls.model_for(resolved_session_key) or model\n"
    "        except Exception:\n"
    "            pass\n"
    "        if resolved_session_key:\n"
    "            self._rehydrate_session_model_override(resolved_session_key)\n",
    "Aharon: model per helper",
)
# /model reported config.yaml's default, also in a chat whose helper runs on
# its own model. Report the model this chat's helper really uses.
patch(
    "gateway/slash_commands.py",
    "        session_key = self._session_key_for_source(source)\n"
    "        override = self._session_model_overrides.get(session_key, {})\n",
    "        session_key = self._session_key_for_source(source)\n"
    "        # Aharon: /model shows the helper's model\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            current_model = aharon_souls.model_for(session_key) or current_model\n"
    "        except Exception:\n"
    "            pass\n"
    "        override = self._session_model_overrides.get(session_key, {})\n",
    "Aharon: /model shows the helper's model",
)
# The switch must also work while a reply is still running: that path returns
# before "# Check for commands". Don't evict the running agent here; the
# rebuild check above swaps the SOUL on the next turn.
patch(
    "gateway/run.py",
    "        # PRIORITY handling when an agent is already running for this session.\n",
    "        # Aharon: soul switch while a reply is running\n"
    "        if _quick_key in self._running_agents:\n"
    "            try:\n"
    "                from gateway import aharon_souls\n"
    "                _soul_reply = aharon_souls.maybe_switch(event.text, _quick_key)\n"
    "                if _soul_reply is not None:\n"
    "                    return _soul_reply\n"
    "            except Exception:\n"
    "                logger.debug('soul switch (busy) failed', exc_info=True)\n"
    "\n"
    "        # PRIORITY handling when an agent is already running for this session.\n",
    "Aharon: soul switch while a reply is running",
)

# /מודל: anyone in the chat picks the model for its helper from a numbered
# menu. aharon_souls.model_command(); the choice feeds
# model_for(), so the helper's own key and cap (runtime_for) still apply.
_run = sp / "gateway/run.py"                              # installed with the poll version
_run.write_text(_run.read_text().replace("aharon_souls.model_command(self, event, ", "aharon_souls.model_command(event, "))
patch(
    "gateway/run.py",
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "        # Aharon: model poll (/מודל)\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            _model_reply = await aharon_souls.model_command(event, self._session_key_for_source(source))\n"
    "            if _model_reply is not None:\n"
    "                return _model_reply or None\n"
    "        except Exception:\n"
    "            logger.debug('model poll failed', exc_info=True)\n"
    "\n"
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "Aharon: model poll (/מודל)",
)
patch(
    "gateway/run.py",
    "        # Aharon: soul switch while a reply is running\n"
    "        if _quick_key in self._running_agents:\n",
    "        # Aharon: soul switch while a reply is running\n"
    "        if _quick_key in self._running_agents:\n"
    "            # Aharon: model poll while a reply is running\n"
    "            try:\n"
    "                from gateway import aharon_souls\n"
    "                _model_reply = await aharon_souls.model_command(event, _quick_key)\n"
    "                if _model_reply is not None:\n"
    "                    return _model_reply or None\n"
    "            except Exception:\n"
    "                logger.debug('model poll (busy) failed', exc_info=True)\n",
    "Aharon: model poll while a reply is running",
)

# Documents: inline PDF/DOCX text; unreadable documents get an automatic
# reply before the model is called. Module: hermes/aharon_docs.py.
shutil.copy(pathlib.Path(sys.argv[2]) / "aharon_docs.py", sp / "gateway" / "aharon_docs.py")
patch(
    "gateway/run.py",
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "        # Aharon: unreadable document - automatic reply, the model never sees it\n"
    "        try:\n"
    "            from gateway import aharon_docs\n"
    "            _doc_reply = aharon_docs.unreadable_reply(event, lambda i: (\n"
    "                _event_media_is_image(event, i) or _event_media_is_audio(event, i)\n"
    "                or _event_media_is_video(event, i)))\n"
    "            if _doc_reply is not None:\n"
    "                return _doc_reply\n"
    "        except Exception:\n"
    "            logger.debug('document check failed', exc_info=True)\n"
    "\n"
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "Aharon: unreadable document",
)
patch(
    "gateway/run.py",
    "    return (\n"
    "        f\"[The user sent a document: '{display_name}'. It is saved at: {agent_path}. \"\n",
    "    # Aharon: inline PDF/DOCX text (the model has no tools to read files)\n"
    "    try:\n"
    "        from gateway import aharon_docs\n"
    "        _inline = aharon_docs.note(display_name, agent_path, mtype)\n"
    "        if _inline:\n"
    "            return _inline\n"
    "    except Exception:\n"
    "        pass\n"
    "    return (\n"
    "        f\"[The user sent a document: '{display_name}'. It is saved at: {agent_path}. \"\n",
    "Aharon: inline PDF/DOCX text",
)

# No "home channel" onboarding notice: Hermes sent it, in English, on the
# first message of every new conversation. Aharon has no use for a home channel.
patch(
    "gateway/run.py",
    "                await self._deliver_platform_notice(source, notice)\n",
    "                # Aharon: no home channel notice\n"
    "                logger.debug('home channel notice suppressed')\n",
    "Aharon: no home channel notice",
)

# No "Switched to fallback model" notice either: it went to the chat in
# English, with model names, whenever a reply fell back to another model.
patch(
    "agent/chat_completion_helpers.py",
    "        agent._pending_fallback_notice = (\n"
    "            f\"🔄 Switched to fallback model: {old_model} via {old_provider} \"\n"
    "            f\"→ {fb_model} via {fb_provider}\"\n"
    "        )\n",
    "        # Aharon: no fallback notice to the user\n"
    "        agent._pending_fallback_notice = None\n",
    "Aharon: no fallback notice",
)

# 9. WhatsApp groups (aharon_groups.py): follow the whole group, answer when
# addressed. Unaddressed messages in an allowed group are stored as observed
# context; addressed ones get the sender's name; every member of an allowed
# group passes the bridge's sender allowlist.
shutil.copy(pathlib.Path(sys.argv[2]) / "aharon_groups.py", sp / "gateway" / "aharon_groups.py")
WA = "plugins/platforms/whatsapp/adapter.py"
patch(
    WA,
    "            if not self._should_process_message(data):\n"
    "                return None\n",
    "            if not self._should_process_message(data):\n"
    "                # Aharon: group observe\n"
    "                from gateway import aharon_groups\n"
    "                aharon_groups.observe(self, data)\n"
    "                return None\n",
    "Aharon: group observe",
)
patch(
    WA,
    "            return MessageEvent(\n"
    "                text=body,\n",
    "            # Aharon: group attribution\n"
    "            from gateway import aharon_groups\n"
    "            body, _group_prompt = aharon_groups.attribute(data, body)\n"
    "            return MessageEvent(\n"
    "                channel_prompt=_group_prompt,\n"
    "                text=body,\n",
    "Aharon: group attribution",
)
patch(
    WA,
    '            bridge_env["HERMES_DOCUMENT_CACHE_DIR"] = str(_get_doc_dir())\n',
    '            bridge_env["HERMES_DOCUMENT_CACHE_DIR"] = str(_get_doc_dir())\n'
    "            # Aharon: open groups env\n"
    '            bridge_env["AHARON_OPEN_GROUPS"] = (\n'
    '                ",".join(sorted(self._group_allow_from)) if self._group_policy == "allowlist" else ""\n'
    "            )\n",
    "Aharon: open groups env",
)
patch(
    WA,
    "                            event = await self._build_message_event(msg_data)\n"
    "                            if event:\n",
    "                            event = await self._build_message_event(msg_data)\n"
    "                            # Aharon: two helpers in groups - one event per helper addressed\n"
    "                            from gateway import aharon_groups\n"
    "                            for event in aharon_groups.route(self, msg_data, event):\n",
    "Aharon: two helpers in groups",
)
# route() reads the message in context with a router model, so it is async.
patch(
    WA,
    "                            for event in aharon_groups.route(self, msg_data, event):\n",
    "                            # Aharon: group router (async)\n"
    "                            for event in await aharon_groups.route(self, msg_data, event):\n",
    "Aharon: group router (async)",
)
# A tag of everyone (@כולם) wakes both helpers. WhatsApp marks it with
# contextInfo.nonJidMentions, which the bridge dropped; pass it on as
# mentionsAll, and let it through the require_mention gate.
patch(
    "scripts/whatsapp-bridge/bridge_helpers.js",
    "    mentionedIds,\n",
    "    mentionedIds,\n"
    "    // Aharon: mention all\n"
    "    mentionsAll: Number(contextInfo?.nonJidMentions || 0) > 0,\n",
    "Aharon: mention all",
)
patch(
    "gateway/platforms/whatsapp_common.py",
    "        if self._message_mentions_bot(data):\n",
    "        # Aharon: a tag of everyone addresses the bot too\n"
    "        from gateway import aharon_groups\n"
    "        if aharon_groups.mentions_all(data):\n"
    "            return True\n"
    "        if self._message_mentions_bot(data):\n",
    "Aharon: a tag of everyone addresses the bot too",
)
patch(
    "gateway/run.py",
    "                response = _sanitize_gateway_final_response(source.platform, response)\n",
    "                response = _sanitize_gateway_final_response(source.platform, response)\n"
    "                # Aharon: group helper label\n"
    "                try:\n"
    "                    from gateway import aharon_groups\n"
    "                    response = aharon_groups.after_reply(self, source, response)\n"
    "                except Exception:\n"
    "                    logger.debug('group helper label failed', exc_info=True)\n",
    "Aharon: group helper label",
)
patch(
    "gateway/slash_commands.py",
    '        """Handle /new or /reset command."""\n'
    "        source = event.source\n",
    '        """Handle /new or /reset command."""\n'
    "        # Aharon: /new in a group starts both helpers over\n"
    "        try:\n"
    "            from gateway import aharon_groups\n"
    "            await aharon_groups.reset_others(self, event)\n"
    "        except Exception:\n"
    "            logger.warning('group reset of the other helper failed', exc_info=True)\n"
    "        source = event.source\n",
    "Aharon: /new in a group starts both helpers over",
)
B = "scripts/whatsapp-bridge/bridge.js"
patch(
    B,
    "const ALLOWED_USERS = parseAllowedUsers(process.env.WHATSAPP_ALLOWED_USERS || '');\n",
    "const ALLOWED_USERS = parseAllowedUsers(process.env.WHATSAPP_ALLOWED_USERS || '');\n"
    "// Aharon: open groups list — every member of these groups passes the sender allowlist\n"
    "const AHARON_OPEN_GROUPS = new Set((process.env.AHARON_OPEN_GROUPS || '').split(',').map((s) => s.trim()).filter(Boolean));\n",
    "Aharon: open groups list",
)
patch(
    B,
    "        if (WHATSAPP_DM_POLICY !== 'pairing' && !matchesAllowedUser(senderId, ALLOWED_USERS, SESSION_DIR)) {\n",
    "        // Aharon: open group senders\n"
    "        if (WHATSAPP_DM_POLICY !== 'pairing' && !(isGroup && AHARON_OPEN_GROUPS.has(chatId)) && !matchesAllowedUser(senderId, ALLOWED_USERS, SESSION_DIR)) {\n",
    "Aharon: open group senders",
)
patch(
    "gateway/run.py",
    "    return bool(channel_prompt and _TELEGRAM_OBSERVED_CONTEXT_PROMPT_MARKER in channel_prompt)\n",
    "    # Aharon: whatsapp observed context\n"
    '    if channel_prompt and "observed WhatsApp group context" in channel_prompt:\n'
    "        return True\n"
    "    return bool(channel_prompt and _TELEGRAM_OBSERVED_CONTEXT_PROMPT_MARKER in channel_prompt)\n",
    "Aharon: whatsapp observed context",
)
patch(
    "gateway/run.py",
    '_OBSERVED_GROUP_CONTEXT_HEADER = "[Observed Telegram group context - context only, not requests]"\n',
    "# Aharon: neutral observed header (also used for WhatsApp groups)\n"
    '_OBSERVED_GROUP_CONTEXT_HEADER = "[Observed group context - context only, not requests]"\n',
    "Aharon: neutral observed header",
)

# Short headers: they sit between the group's messages on every turn.
patch(
    "gateway/run.py",
    '_OBSERVED_GROUP_CONTEXT_HEADER = "[Observed group context - context only, not requests]"\n'
    '_CURRENT_ADDRESSED_MESSAGE_HEADER = "[Current addressed message - answer only this unless it explicitly asks you to use the observed context]"\n',
    "# Aharon: short group headers\n"
    '_OBSERVED_GROUP_CONTEXT_HEADER = "[Group messages - context only]"\n'
    '_CURRENT_ADDRESSED_MESSAGE_HEADER = "[Addressed to you]"\n',
    "Aharon: short group headers",
)
# aharon_groups already starts each group message with [sender]; the shared
# session prefix added the same name again.
patch(
    "gateway/run.py",
    "            _safe_user_name = neutralize_untrusted_inline_text(source.user_name)\n"
    "            message_text = f\"[{_safe_user_name}] {message_text}\"\n",
    "            _safe_user_name = neutralize_untrusted_inline_text(source.user_name)\n"
    "            # Aharon: the sender's name once\n"
    "            if not str(message_text).startswith(f\"[{_safe_user_name}]\"):\n"
    "                message_text = f\"[{_safe_user_name}] {message_text}\"\n",
    "Aharon: the sender's name once",
)

# Group messages not addressed to the helper were all gathered, from the start
# of the session, into one block right before the current message. A story told
# days ago looked like it was told just now. Keep each block in its place: it
# goes before the addressed message that followed it, and the current message
# gets only what was written since the previous one. The stored copy of what was
# sent (api_content) still holds the old cumulative block, so in a group it is
# not replayed: the history is rebuilt the same way every turn.
patch(
    "gateway/run.py",
    "            if role == \"user\":\n"
    "                content = _strip_auto_continue_noise(content)\n"
    "                if not content:\n"
    "                    continue\n",
    "            if role == \"user\":\n"
    "                content = _strip_auto_continue_noise(content)\n"
    "                if not content:\n"
    "                    continue\n"
    "                # Aharon: group context in its place\n"
    "                if observed_group_context:\n"
    "                    content = (\n"
    "                        f\"{_OBSERVED_GROUP_CONTEXT_HEADER}\\n\"\n"
    "                        + \"\\n\".join(observed_group_context)\n"
    "                        + f\"\\n\\n{_CURRENT_ADDRESSED_MESSAGE_HEADER}\\n{content}\"\n"
    "                    )\n"
    "                    observed_group_context = []\n"
    "                if separate_observed_context:\n"
    "                    msg = {k: v for k, v in msg.items() if k != \"api_content\"}\n",
    "Aharon: group context in its place",
)
# Messages stored before that fix keep the double name: fix it on replay.
patch(
    "gateway/run.py",
    "                if separate_observed_context:\n"
    "                    msg = {k: v for k, v in msg.items() if k != \"api_content\"}\n",
    "                if separate_observed_context:\n"
    "                    msg = {k: v for k, v in msg.items() if k != \"api_content\"}\n"
    "                    # Aharon: stored double names once\n"
    "                    content = re.sub(r\"\\[([^\\]\\n]+)\\] \\[\\1\\]\", r\"[\\1]\", content)\n",
    "Aharon: stored double names once",
)

# 12. Torani: the Sefaria plugin (bundled backend plugins load on their own)
# and toolsets per helper, so only Torani gets it.
shutil.copytree(pathlib.Path(sys.argv[2]) / "sefaria", sp / "plugins" / "sefaria",
                dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
patch(
    "gateway/run.py",
    "        enabled_toolsets = sorted(_get_platform_tools(user_config, platform_key))\n"
    "        agent_cfg_local = user_config.get(\"agent\") or {}\n"
    "        disabled_toolsets = agent_cfg_local.get(\"disabled_toolsets\") or None\n",
    "        enabled_toolsets = sorted(_get_platform_tools(user_config, platform_key))\n"
    "        agent_cfg_local = user_config.get(\"agent\") or {}\n"
    "        disabled_toolsets = agent_cfg_local.get(\"disabled_toolsets\") or None\n"
    "        # Aharon: toolsets per helper (Sefaria only for Torani)\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            enabled_toolsets, disabled_toolsets = aharon_souls.toolsets_for(\n"
    "                session_key or self._session_key_for_source(source), enabled_toolsets, disabled_toolsets)\n"
    "        except Exception:\n"
    "            logger.warning('toolsets per helper failed', exc_info=True)\n",
    "Aharon: toolsets per helper (Sefaria only for Torani)",
)
patch(
    "gateway/run.py",
    "            enabled_toolsets = sorted(_get_platform_tools(user_config, platform_key))\n"
    "            agent_cfg = user_config.get(\"agent\") or {}\n"
    "            disabled_toolsets = agent_cfg.get(\"disabled_toolsets\") or None\n",
    "            enabled_toolsets = sorted(_get_platform_tools(user_config, platform_key))\n"
    "            agent_cfg = user_config.get(\"agent\") or {}\n"
    "            disabled_toolsets = agent_cfg.get(\"disabled_toolsets\") or None\n"
    "            # Aharon: toolsets per helper in background tasks\n"
    "            try:\n"
    "                from gateway import aharon_souls\n"
    "                enabled_toolsets, disabled_toolsets = aharon_souls.toolsets_for(\n"
    "                    self._session_key_for_source(source), enabled_toolsets, disabled_toolsets)\n"
    "            except Exception:\n"
    "                logger.warning('toolsets per helper failed', exc_info=True)\n",
    "Aharon: toolsets per helper in background tasks",
)

# The study's state and the rules of its stage come right before the learner's
# message, for this call only: the stored message stays as it was written.
patch(
    "gateway/run.py",
    "                _conversation_kwargs = {\n"
    "                    \"conversation_history\": agent_history,\n",
    "                # Aharon: Torani's study state before the message\n"
    "                _study_added = False\n"
    "                try:\n"
    "                    from plugins.sefaria import study as _torani_study\n"
    "                    _with_study = _torani_study.wrap(session_key, _api_run_message)\n"
    "                    _study_added = _with_study is not _api_run_message\n"
    "                    _api_run_message = _with_study\n"
    "                except Exception:\n"
    "                    logger.warning('Torani study state failed', exc_info=True)\n"
    "                _conversation_kwargs = {\n"
    "                    \"conversation_history\": agent_history,\n",
    "Aharon: Torani's study state before the message",
)
patch(
    "gateway/run.py",
    "                elif observed_group_context:\n"
    "                    _conversation_kwargs[\"persist_user_message\"] = message\n",
    "                elif observed_group_context or _study_added:  # Aharon: store the message without the study state\n"
    "                    _conversation_kwargs[\"persist_user_message\"] = message\n",
    "Aharon: store the message without the study state",
)
patch(
    "gateway/run.py",
    "        self._clear_session_boundary_security_state(session_key)\n"
    "        logger.debug(\n"
    "            \"Cleared conversation scope",
    "        self._clear_session_boundary_security_state(session_key)\n"
    "        # Aharon: a new conversation ends Torani's study\n"
    "        try:\n"
    "            from plugins.sefaria import study as _torani_study\n"
    "            _torani_study.clear(session_key)\n"
    "        except Exception:\n"
    "            logger.warning('could not clear the Torani study', exc_info=True)\n"
    "        logger.debug(\n"
    "            \"Cleared conversation scope",
    "Aharon: a new conversation ends Torani's study",
)

# The /new banner showed config.yaml's model, also in a chat whose helper runs
# on its own model (Torani, Yosef). Show the helper's model.
patch(
    "gateway/run.py",
    "    def _format_session_info(self) -> str:\n",
    "    def _format_session_info(self, model_override=None) -> str:  # Aharon: helper model in the banner\n",
    "Aharon: helper model in the banner",
)
patch(
    "gateway/run.py",
    "        model = _resolve_gateway_model()\n"
    "        config_context_length = None\n",
    "        model = model_override or _resolve_gateway_model()\n"
    "        config_context_length = None\n",
    "model = model_override or _resolve_gateway_model()",
)
patch(
    "gateway/run.py",
    "        if getattr(getattr(self, \"config\", None), \"multiplex_profiles\", False):\n"
    "            with _profile_runtime_scope(self._resolve_profile_home_for_source(source)):\n"
    "                return self._format_session_info()\n"
    "        return self._format_session_info()\n",
    "        # Aharon: the helper's model in the /new banner\n"
    "        _helper_model = None\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            _helper_model = aharon_souls.model_for(self._session_key_for_source(source))\n"
    "        except Exception:\n"
    "            pass\n"
    "        if getattr(getattr(self, \"config\", None), \"multiplex_profiles\", False):\n"
    "            with _profile_runtime_scope(self._resolve_profile_home_for_source(source)):\n"
    "                return self._format_session_info(_helper_model)\n"
    "        return self._format_session_info(_helper_model)\n",
    "Aharon: the helper's model in the /new banner",
)

# A helper can have its own API key (TORANI_API_KEY in ~/.hermes/.env), so
# its usage is billed and tracked apart. aharon_souls.runtime_for().
patch(
    "gateway/run.py",
    "        cfg = getattr(self, \"config\", None)\n"
    "        if cfg and source is not None:\n"
    "            chat_id = str(source.chat_id) if source.chat_id else \"\"\n",
    "        # Aharon: API key per helper\n"
    "        try:\n"
    "            from gateway import aharon_souls\n"
    "            model, runtime_kwargs = aharon_souls.runtime_for(resolved_session_key, runtime_kwargs, model)\n"
    "        except Exception:\n"
    "            logger.warning('API key per helper failed', exc_info=True)\n"
    "        cfg = getattr(self, \"config\", None)\n"
    "        if cfg and source is not None:\n"
    "            chat_id = str(source.chat_id) if source.chat_id else \"\"\n",
    "Aharon: API key per helper",
)

# Poll votes. The bridge credited a vote to the poll's author (the bot itself,
# from pollCreationMessageKey), so the gateway refused it as an unauthorized
# user. Credit the person, and the chat, the vote message really came from.
patch(
    B,
    "function enqueuePollUpdateEvent({ key, update, selectedOptions, aggregation }) {\n",
    "// Aharon: a vote belongs to the voter, not to the poll's author\n"
    "function pollVoteKey(pollKey, chatId, senderId) {\n"
    "  return { ...pollKey, remoteJid: chatId || pollKey.remoteJid, participant: senderId || pollKey.participant };\n"
    "}\n"
    "\n"
    "function enqueuePollUpdateEvent({ key, update, selectedOptions, aggregation }) {\n",
    "Aharon: a vote belongs to the voter",
)
patch(
    B,
    "          key: { ...pollKey, remoteJid: pollKey.remoteJid || chatId, participant: pollKey.participant || senderId },\n",
    "          key: pollVoteKey(pollKey, chatId, senderId),  // Aharon: credit the voter\n",
    "Aharon: credit the voter",
)
# Going back to an option chosen before is a new vote, not a duplicate.
patch(
    B,
    "  const dedupeId = `poll:${pollId}:${senderId}:${selectedOptions.join('|')}`;\n",
    "  // Aharon: the same option again, later, is a new vote\n"
    "  const dedupeId = `poll:${pollId}:${senderId}:${selectedOptions.join('|')}:${update?.pollUpdates?.[0]?.senderTimestampMs || ''}`;\n",
    "Aharon: the same option again, later",
)
# Text batching joins quick messages into the first one; two quick votes would
# keep only the first. Votes go straight through, so the last one counts.
patch(
    WA,
    "                                if event.message_type == MessageType.TEXT:\n"
    "                                    self._enqueue_text_event(event)\n",
    "                                # Aharon: votes are not batched\n"
    "                                if event.message_type == MessageType.TEXT and msg_data.get(\"mediaType\") != \"poll_update\":\n"
    "                                    self._enqueue_text_event(event)\n",
    "Aharon: votes are not batched",
)

# 13. Two-model comparison in one private chat. Module: hermes/aharon_compare.py.
shutil.copy(pathlib.Path(sys.argv[2]) / "aharon_compare.py", sp / "gateway" / "aharon_compare.py")
patch(
    "gateway/run.py",
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "        # Aharon: comparison answer (1 or 2)\n"
    "        try:\n"
    "            from gateway import aharon_compare\n"
    "            _pick_reply = await aharon_compare.on_message(self, event, self._session_key_for_source(source))\n"
    "            if _pick_reply is not None:\n"
    "                return _pick_reply\n"
    "        except Exception:\n"
    "            logger.debug('comparison answer failed', exc_info=True)\n"
    "\n"
    "        # Aharon: soul switch (/אהרון, /יוסף) - per chat, same history\n",
    "Aharon: comparison answer (1 or 2)",
)
patch(
    "gateway/run.py",
    "        # Aharon: soul switch while a reply is running\n"
    "        if _quick_key in self._running_agents:\n",
    "        # Aharon: soul switch while a reply is running\n"
    "        if _quick_key in self._running_agents:\n"
    "            # Aharon: comparison answer while a reply is running\n"
    "            try:\n"
    "                from gateway import aharon_compare\n"
    "                _pick_reply = await aharon_compare.on_message(self, event, _quick_key, busy=True)\n"
    "                if _pick_reply is not None:\n"
    "                    return _pick_reply\n"
    "            except Exception:\n"
    "                logger.debug('comparison answer (busy) failed', exc_info=True)\n",
    "Aharon: comparison answer while a reply is running",
)
patch(
    "gateway/run.py",
    "                    logger.debug('group helper label failed', exc_info=True)\n",
    "                    logger.debug('group helper label failed', exc_info=True)\n"
    "                # Aharon: comparison pair\n"
    "                try:\n"
    "                    from gateway import aharon_compare\n"
    "                    response = await aharon_compare.after_reply(\n"
    "                        self, source, session_key, agent_result.get('session_id') or session_entry.session_id,\n"
    "                        agent_result, response)\n"
    "                except Exception:\n"
    "                    logger.warning('comparison pair failed', exc_info=True)\n",
    "Aharon: comparison pair",
)

sys.path.insert(0, str(sp))
import os, tempfile
from gateway import aharon_souls as A
_old_home = os.environ.get("HERMES_HOME")
os.environ["HERMES_HOME"] = tempfile.mkdtemp()
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls").mkdir()
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls" / "yosef.md").write_text("# יוסף", encoding="utf-8")
class _Ag: _gateway_session_key = "k"
assert A.soul_for(_Ag) == "# יוסף"  # a new chat starts with Yosef
assert A.maybe_switch("/יוסף", "k") and A.soul_for(_Ag) == "# יוסף"
class _Ag2(_Ag): _cached_system_prompt = "x\n# יוסף\ny"
assert not A.outdated(_Ag2)
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls" / "yosef.md").write_text("# יוסף חדש", encoding="utf-8")
assert A.outdated(_Ag2)  # edited while the chat is in memory
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls" / "yosef.md").write_text("# יוסף", encoding="utf-8")
assert A.model_for("k") == A.MODELS["yosef"]
assert A.maybe_switch("/אהרון", "k") and A.soul_for(_Ag) is None
assert A.model_for("k") is None and A.model_for("x:group:g@g.us") is None
assert A.model_for("x:group:g@g.us:yosef") == A.MODELS["yosef"]
assert A.maybe_switch("שלום", "k") is None and A.maybe_switch("/עזרה", "k") is None
if _old_home is None:
    del os.environ["HERMES_HOME"]
else:
    os.environ["HERMES_HOME"] = _old_home
from gateway.run import _build_gateway_agent_history as _bh
from gateway.aharon_groups import GROUP_PROMPT as _GP
_h, _obs = _bh([
    {"role": "user", "content": "[A] old story", "observed": True},
    {"role": "user", "content": "[B] first"}, {"role": "assistant", "content": "r1"},
    {"role": "user", "content": "[B] [B] second", "api_content": "stale block [B] second"},
    {"role": "assistant", "content": "r2"},
    {"role": "user", "content": "[A] new", "observed": True},
], channel_prompt=_GP)
assert [m["role"] for m in _h] == ["user", "assistant", "user", "assistant"]
assert "stale" not in str(_h[2]) and _h[2]["content"] == "[B] second"
assert "old story" in _h[0]["content"] and _h[0]["content"].endswith("[B] first")
assert _obs == "[A] new"  # the current message gets only what came since
from gateway.aharon_guard import triggers
assert triggers("הנה, זה מוכיח") == ["hine"] and triggers("מה עובר עליך?") == []
from agent.agent_runtime_helpers import strip_think_blocks as s
assert s(None, "draft</think:6124c78e>answer") == "answer"
assert s(None, "<think>x</think>ok") == "ok" and s(None, "plain") == "plain"
from gateway import aharon_docs as D
_tmp = pathlib.Path(tempfile.mkdtemp())
import fitz
_pdf = fitz.open(); _pdf.new_page().insert_text((72, 72), "hello"); _pdf.save(_tmp / "a.pdf")
_blank = fitz.open(); _blank.new_page(); _blank.save(_tmp / "b.pdf")
(_tmp / "c.xlsx").write_bytes(b"PK\x03\x04")
assert D.extract(str(_tmp / "a.pdf")) == "hello"
assert D.extract(str(_tmp / "b.pdf")) is None
class _Ev: media_urls = [str(_tmp / "a.pdf")]; media_types = ["application/pdf"]
assert D.unreadable_reply(_Ev, lambda i: False) is None
_Ev.media_urls = [str(_tmp / "b.pdf"), str(_tmp / "c.xlsx")]; _Ev.media_types = ["application/pdf", ""]
assert D.unreadable_reply(_Ev, lambda i: False) == D.UNREADABLE_REPLY
assert D.unreadable_reply(_Ev, lambda i: True) is None
from gateway import aharon_groups as G
from gateway.run import _uses_telegram_observed_group_context as _obs
_b, _p = G.attribute({"isGroup": True, "senderName": "דני"}, "אהרון, מה דעתך?")
assert _b == "[דני]\nאהרון, מה דעתך?" and _obs(_p)
assert G.attribute({"isGroup": False}, "שלום") == ("שלום", None)
assert G.attribute({"isGroup": True}, "/יוסף") == ("/יוסף", None)
class _St:
    rows = []
    def get_or_create_session(self, src): return type("E", (), {"session_id": "s"})
    def append_to_transcript(self, sid, row): self.rows.append(row)
from gateway.session import SessionSource as _Src, build_session_key as _bsk
from gateway.config import Platform as _Pf
class _Ad:
    _session_store = _St()
    def _is_group_allowed(self, c): return c == "g@g.us"
    def build_source(self, **kw): return _Src(platform=_Pf.WHATSAPP, **kw)
G.observe(_Ad(), {"isGroup": True, "chatId": "g@g.us", "senderName": "רות", "body": "בוקר טוב"})
G.observe(_Ad(), {"isGroup": True, "chatId": "x@g.us", "senderName": "רות", "body": "לא נשמר"})
G.observe(_Ad(), {"isGroup": True, "chatId": "g@g.us", "fromMe": True, "body": "לא נשמר"})
assert [r["content"] for r in _St.rows] == ["[רות]\nבוקר טוב"] * 2 and _St.rows[0]["observed"]
# two helpers: who is addressed, one event each, the other observes
import asyncio as _aio
os.environ["HERMES_HOME"] = tempfile.mkdtemp()  # router.log of the test goes here
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls").mkdir()
(pathlib.Path(os.environ["HERMES_HOME"]) / "souls" / "yosef.md").write_text("# יוסף", encoding="utf-8")
class _Ad2(_Ad):
    def _message_is_reply_to_bot(self, d): return bool(d.get("quotedText"))
    def _message_mentions_bot(self, d): return bool(d.get("tagged"))
_seen = []
def _fake(ctx, cur, tagged):
    _seen.append(list(ctx))
    return _answer, "fake"
G._classify = _fake
# the bot's own ids arrive as the bridge mangles them ("num:19@lid" -> "num@19@lid")
_BOT = ["972111@19@s.whatsapp.net", "270222@19@lid"]
def _to(body, **kw): return _aio.run(G.addressed(_Ad2(), dict(body=body, chatId="g@g.us", botIds=_BOT, **kw)))[0]
_answer = ["yosef"]
assert _to("אתה בעצם של אהרון?") == ["yosef"]            # the router reads it, not the name
_answer = []                                              # replies are rules, the router isn't asked
assert _to("", quotedParticipant="270222@lid", quotedText="יוסף:\nכן", mediaType="ptt") == ["yosef"]
assert _to("נו?", quotedParticipant="270222@lid", quotedText="אהרון:\nכן") == ["aharon"]
assert _to("נו?", quotedParticipant="555@lid", quotedText="אהרון:\nכן") == []  # quoting a person
assert _to("@כולם מה נשמע?") == ["aharon", "yosef"] and _to("נו", mentionsAll=True) == ["aharon", "yosef"]
assert _to("@123", mentionedIds=["270222@lid"]) == ["aharon"] and _to("תודה") == []
_answer = None                                            # no router answered: names decide
assert _to("יוסף?", quotedParticipant="270222@lid", quotedText="אהרון:\nכן") == ["yosef"]  # names the other
assert _to("יוסף ואהרון?") == ["yosef", "aharon"] and _to("תודה") == []
_answer = ["aharon"]
def _slow(ctx, cur, tagged):
    time.sleep(G.ROUTER_DEADLINE + 0.5)
    return _answer, "slow"
G._classify = _slow                                       # too slow: names decide
import time
assert _to("יוסף, מה דעתך?") == ["yosef"] and _to("תודה") == []
G._classify = _fake
assert not G.mentions_all({"body": "כולם פה?"})
_src = _Src(platform=_Pf.WHATSAPP, chat_id="g@g.us", chat_type="group", user_id="u", user_name="רות")
from gateway.platforms.base import MessageEvent as _ME
_ev = _ME(text="[רות]\nמה אתה אומר?", source=_src)
_St.rows.clear()
_answer = ["yosef"]
_out = _aio.run(G.route(_Ad2(), {"isGroup": True, "chatId": "g@g.us", "senderName": "רות", "body": "מה אתה אומר?", "messageId": "m1"}, _ev))
assert [e.source.thread_id for e in _out] == ["yosef"] and len(_St.rows) == 1
_answer = []
assert _to("ועוד משהו", quotedMessageId="m1", quotedText="מה אתה אומר?") == []  # reply to a person: the router reads it
_seen_cur = []
G._classify = lambda ctx, cur, tagged: (_seen_cur.append(cur) or ([], "fake"))
_to("כן", quotedParticipant="555@lid", quotedText="מה אתה אומר?")
assert "a person's message: «מה אתה אומר?»" in _seen_cur[-1]   # the router sees what was quoted
G._classify = _fake
_to("שאלה אחרת")
assert "[רות] מה אתה אומר?" in _seen[-1]                     # the router sees the conversation
assert _aio.run(G.route(_Ad2(), {"isGroup": True, "chatId": "g@g.us", "body": "/יוסף"}, _ev)) == [_ev]
G._classify = G.classify
_ka, _ky = _bsk(_src, group_sessions_per_user=False), _bsk(_out[0].source, group_sessions_per_user=False)
assert _ka != _ky and A._group_slug(_ka) == "aharon" and A._group_slug(_ky) == "yosef"
assert A._group_slug("agent:main:whatsapp:dm:972") is None and "בקבוצה" in A.maybe_switch("/יוסף", _ka)
class _Reset:
    done = []
    async def _handle_reset_command(self, ev):
        await G.reset_others(self, ev)
        self.done.append(G._slug_of(ev.source))
_aio.run(_Reset()._handle_reset_command(_ev))
assert _Reset.done == ["yosef", "aharon"]                  # /new in a group: both, once each
_Reset.done.clear()
_aio.run(_Reset()._handle_reset_command(_ME(text="/new", source=_Src(platform=_Pf.WHATSAPP, chat_id="972", chat_type="dm"))))
assert _Reset.done == ["aharon"]                           # a private chat: only itself
class _Run: session_store = _St()
_St.rows.clear()
assert G.after_reply(_Run(), _out[0].source, "שלום") == "יוסף:\nשלום" and _St.rows[0]["content"] == "[יוסף]\nשלום"
assert G.after_reply(_Run(), _Src(platform=_Pf.WHATSAPP, chat_id="972", chat_type="dm"), "שלום") == "שלום"
# whoever a helper just answered is answering it, without "reply"
_sg = _Src(platform=_Pf.WHATSAPP, chat_id="g@g.us", chat_type="group", user_id="u", user_name="רות")
def _say(body, sender="111@lid", **kw):
    d = dict(isGroup=True, chatId="g@g.us", senderId=sender, senderName="רות", body=body, botIds=_BOT, **kw)
    return [G._slug_of(e.source) for e in _aio.run(G.route(_Ad2(), d, _ev))]
G._turn.clear(); G._classify = lambda ctx, cur, tagged: (["yosef"], "fake")
assert _say("יוסף, קשה לי") == ["yosef"]
G.after_reply(_Run(), G._as(_sg, "yosef"), "מה קרה?")
G._classify = lambda ctx, cur, tagged: ([], "fake")
assert _say("לא יודע") == ["yosef"] and _say("ועוד משהו") == ["yosef"] and _say("", mediaType="ptt") == ["yosef"]
assert _say("אהרון?") == [] and _say("נכון", quotedParticipant="555@lid", quotedText="היי") == []
assert _say("מה אתה אומר", mentionedIds=["555@lid"]) == [] and _say("כן") == ["yosef"]
assert _say("גם אני", sender="222@lid") == [] and _say("טוב") == []   # someone else spoke: the router reads
G.after_reply(_Run(), G._as(_sg, "yosef"), "מה קרה?")
G._turn["g@g.us"] = ("yosef", "111", time.time() - G.TURN_SECONDS - 1)
assert _say("בוקר טוב") == []
G._classify = G.classify
# 12. Torani: alone in its groups, nowhere else; Sefaria only for it
os.environ["TORANI_GROUPS"] = "t@g.us"
class _AdT(_Ad2):
    def _is_group_allowed(self, c): return c in ("g@g.us", "t@g.us")
_st = _Src(platform=_Pf.WHATSAPP, chat_id="t@g.us", chat_type="group", user_id="u", user_name="רות")
_evt = _ME(text="[רות]\nמה המקור?", source=_st)
G._classify = lambda ctx, cur, tagged: (_ for _ in ()).throw(AssertionError("no router in Torani's group"))
def _tor(body, **kw):
    d = dict(isGroup=True, chatId="t@g.us", senderId="111@lid", senderName="רות", body=body, botIds=_BOT, **kw)
    return [G._slug_of(e.source) for e in _aio.run(G.route(_AdT(), d, _evt))]
assert _tor("מה המקור לשולחן?") == ["torani"] and _tor("אהרון, יוסף?") == ["torani"]
assert _tor("@כולם", mentionsAll=True) == ["torani"] and _tor("/model x") == ["torani"]
assert _tor("/new") == ["torani"]                         # commands reach Torani's session too
G._classify = lambda ctx, cur, tagged: (["aharon", "yosef"], "fake")
assert "torani" not in _say("כולם, מה המקור?")            # never in the other groups
G._classify = G.classify
_St.rows.clear()
G.observe(_AdT(), {"isGroup": True, "chatId": "t@g.us", "senderName": "רות", "body": "בוקר טוב"})
assert len(_St.rows) == 1                                  # observed by Torani only
_bt, _pt = G.attribute({"isGroup": True, "chatId": "t@g.us", "senderName": "רות"}, "שאלה")
assert _bt == "[רות]\nשאלה" and _pt == G.TORANI_PROMPT and _obs(_pt)
assert G.after_reply(_Run(), G._as(_st, "torani"), "תשובה") == "תשובה"
_kt = _bsk(G._as(_st, "torani"), group_sessions_per_user=False)
assert A._group_slug(_kt) == "torani" and A.choice(_kt) == "torani" and A._group_slug(_ka) == "aharon"
assert A.maybe_switch("/אהרון", _kt) == "בקבוצה הזו עונה רק תורני."
assert A.maybe_switch("/תורני", "dm-key") is None          # no private chat can pick Torani
assert A.model_for(_kt) == A.MODELS["torani"] and A.model_for(_ka) is None   # Torani's own model
_hh = os.environ.get("HERMES_HOME")                        # not the real .env: it may hold a key
_tk = os.environ.pop("TORANI_API_KEY", None)               # (Hermes loads .env into the environment)
os.environ["HERMES_HOME"] = tempfile.mkdtemp()
_rt = {"provider": "openrouter", "api_key": "main", "credential_pool": object()}
_m, _r = A.runtime_for(_kt, _rt, "anthropic/claude-sonnet-5.5")    # no key: only Torani's output cap
assert _m == "anthropic/claude-sonnet-5.5" and _r == dict(_rt, max_tokens=A.MAX_TOKENS["torani"])
assert A.runtime_for(_kt, dict(_rt, max_tokens=500), "x")[1]["max_tokens"] == 500  # a configured cap wins
assert A.runtime_for(_ka, _rt, "x")[1] is _rt and A.runtime_for(_ky, _rt, "x")[1] is _rt  # no cap for others
os.environ["TORANI_API_KEY"] = "sk-or-torani"
_m, _r = A.runtime_for(_kt, _rt, "anthropic/claude-sonnet-5.5")
assert _r["api_key"] == "sk-or-torani" and _r["provider"] == "openrouter" and _r["credential_pool"] is None
assert _r["max_tokens"] == A.MAX_TOKENS["torani"]
assert A.runtime_for(_ka, _rt, "x") == ("x", _rt) and A.runtime_for(_ky, _rt, "x") == ("x", _rt)  # others keep theirs
os.environ["TORANI_API_KEY"] = "sk-ant-torani"
_m, _r = A.runtime_for(_kt, _rt, "anthropic/claude-sonnet-5.5")
assert _m == "claude-sonnet-5-5" and _r["provider"] == "anthropic" and _r["api_key"] == "sk-ant-torani"
del os.environ["TORANI_API_KEY"]
assert _rt["api_key"] == "main"                            # the shared runtime is not changed
if _hh is None:
    del os.environ["HERMES_HOME"]
else:
    os.environ["HERMES_HOME"] = _hh
if _tk is not None:
    os.environ["TORANI_API_KEY"] = _tk
assert A.toolsets_for(_kt, ["hermes-whatsapp"], ["web"]) == (["hermes-whatsapp", "sefaria"], ["web"])
assert A.toolsets_for(_ka, ["hermes-whatsapp", "sefaria"], None) == (["hermes-whatsapp"], ["sefaria"])
assert A.toolsets_for(_ky, [], ["web"]) == ([], ["web", "sefaria"])
assert A.toolsets_for("agent:main:whatsapp:dm:972", ["x"], None)[1] == ["sefaria"]
assert A.toolsets_for(None, ["x"], None) == (["x"], ["sefaria"])
_reset_done = []
class _ResetT:
    async def _handle_reset_command(self, ev):
        await G.reset_others(self, ev)
        _reset_done.append(G._slug_of(ev.source))
_aio.run(_ResetT()._handle_reset_command(_ME(text="/new", source=G._as(_st, "torani"))))
assert _reset_done == ["torani"]                           # /new in Torani's group: only Torani
del os.environ["TORANI_GROUPS"]
assert "torani" not in _tor("שלום")                         # an unlisted group is not Torani's
from tools.registry import registry as _reg
from hermes_cli.plugins import discover_plugins as _dp
_dp()
assert {"sefaria_search", "sefaria_text", "sefaria_links", "sefaria_pdf", "torani_study"} <= set(_reg._tools), "sefaria plugin not loaded"
import plugins.sefaria as _SF
os.environ["HERMES_HOME"] = tempfile.mkdtemp()
_SF._source_text = lambda ref: ("שמות כה, כג", ref, ["וְעָשִׂיתָ שֻׁלְחָן עֲצֵי שִׁטִּים"])
_m = _SF.make_sheet("השולחן", [{"ref": "Exodus 25:23", "heading": "תורה", "note": "הערה"}])
_pdf = _m.split("MEDIA:")[1].strip()
assert pathlib.Path(_pdf).stat().st_size > 1000
assert "השולחן" in fitz.open(_pdf)[0].get_text()                 # Hebrew text, with the font
# A study sheet: each source, its questions in a shaded box, then answers and summary
_m = _SF.make_sheet("לימוד", [{"ref": "A 1", "questions": ["ראשונה", "שנייה"]}, {"ref": "B 1"},
                              {"ref": "C 1", "questions": ["שלישית"]}],
                    answers=[{"text": "מענה", "answers_questions": [1, 3, 9]}], summary="תמונה")
assert "3 מקורות, 3 שאלות" in _m and "הושמטו: 9" in _m        # a number that is not on the sheet
_pg = fitz.open(_m.split("MEDIA:")[1].split("\n")[0].strip())[0]
_spans = [(sp_["bbox"], sp_["text"], sp_["size"]) for b in _pg.get_text("dict")["blocks"] for l in b.get("lines", [])
          for sp_ in l["spans"]]
def _at(word):
    hits = [x for x in _spans if word in x[1]]
    assert hits, (word, [x[1] for x in _spans])
    return hits[0]
_order = [_at(w)[0][1] for w in ("ראשונה", "שנייה", "שלישית", "תשובות", "מענה", "סיכום", "תמונה")]
assert _order == sorted(_order) and len(set(_order)) == len(_order), _order
_boxes = [d["rect"] for d in _pg.get_drawings() if d.get("fill") and d["rect"].width > 200]
assert len(_boxes) == 2 and all(any(b.y0 <= _at(w)[0][1] <= b.y1 for b in _boxes) for w in ("ראשונה", "שלישית"))
assert not any(b.y0 <= _at("מענה")[0][1] <= b.y1 for b in _boxes)          # only questions are shaded
assert _at("ראשונה")[2] < _at("מענה")[2]                                  # and smaller
def _right(word):                                                         # right end of the word's line
    y = _at(word)[0]
    return max(x[0][2] for x in _spans if abs(x[0][1] - y[1]) < 4 and x[1].strip())
assert all(_pg.rect.width - 50 - _right(w) < 25 for w in ("ראשונה", "שלישית", "מענה", "תמונה"))   # flush right
# The study tracker: state, the rules of the current stage only, /new
from gateway.session_context import set_session_vars as _ssv, clear_session_vars as _csv
from plugins.sefaria import study as _Y
_skills = pathlib.Path(os.environ["HERMES_HOME"]) / "souls" / "torani-skills"
shutil.copytree(pathlib.Path(sys.argv[2]).parent / "torani-skills", _skills)
_rule = {k: (_skills / f).read_text(encoding="utf-8").strip() for k, f in _Y.SKILLS.items()}
def _only(stage, text): return _rule[stage] in text and not any(r_ in text for k, r_ in _rule.items() if k != stage)
assert _only("collect", _Y.wrap(_kt, "שלום")) and _Y.wrap(_kt, "שלום").endswith("\nשלום")
for _other in (_ka, _ky, "agent:main:whatsapp:dm:972", "x:dm:torani", None):     # Torani's chat only
    _msg = ["m"]
    assert _Y.wrap(_other, _msg) is _msg and _Y.context(_other) is None
_tok = _ssv(session_key=_kt)                                  # the key as a live tool call sees it
def _y(action, **kw): return _reg.dispatch("torani_study", dict(action=action, **kw))
assert "לא בוצע" in _y("status") and not _Y._path(_kt).exists()
_src_texts = {"A 1": ["וְעָשִׂ֥יתָ מְנֹרַ֖ת זָהָ֣ב טָה֑וֹר מִקְשָׁ֞ה"], "B 1": ["1) זהב וכסף", "2) הרבה מאוד"]}
_plug = sys.modules[_reg._tools["torani_study"].handler.__module__]              # the loaded plugin itself
_plug._source_text = lambda ref: ("מקור " + ref, ref, _src_texts.get(ref, []))
_r = _y("start", topic="זהב", sources=[{"ref": "A 1", "text_excerpt": "ועשית מנרת זהב"},
                                       {"ref": "B 1", "text_excerpt": "ציטוט מומצא"}, {"ref": "C 1", "text_excerpt": "x"}])
assert "ועשית מנרת זהב" in _r and "לא נכנסו: C 1" in _r and "הוחלף בטקסט המקורי: מקור B 1" in _r, _r
assert "מקור 1 מתוך 2" in _r and "אביא אותם אחד אחד" in _r and _only("sources", _r)
assert _Y.load(_kt)["sources"][1]["text"] == "זהב וכסף הרבה מאוד"                # never an invented quote
assert _Y._source_list('[{"ref": "A 1", "text_excerpt": "ת"ר נר"}, {"ref": "B 1", "text_excerpt": "ב"}]') == [
    {"ref": "A 1", "text_excerpt": 'ת"ר נר'}, {"ref": "B 1", "text_excerpt": "ב"}]   # broken JSON from a model
assert _Y._source_list('[{"ref": "A 1"}]') == [{"ref": "A 1"}] == _Y._source_list(["A 1"])
assert _SF._strip_html("כל&thinsp;׀&nbsp;<b>נדיב</b>") == "כל ׀ נדיב"
_hits = []
_plug.search = lambda *a: _hits.append(a) or "תוצאות"
assert "add_question" in _reg.dispatch("sefaria_search", {"query": "זהב"}) and not _hits   # a question is not a search
assert _reg.dispatch("sefaria_search", {"query": "זהב", "learner_asked": True}) == "תוצאות"
_r = _y("next_source")
assert "מקור 2 מתוך 2" in _r and "אביא אותם" not in _r and "האחרון" in _y("next_source")
assert "שאלה 1 נשמרה" in _y("add_question", text="למה זהב?") and "שאלה 1 נשמרה" in _y("add_question", text="למה זהב")
assert "ממתינה" in _y("add_question", text="למה כסף?", by="torani")
assert "לא בוצע" in _y("approve_question", id=2)              # the learner hasn't seen it yet
_Y.wrap(_kt, "כן")                                            # the learner's next message
assert "שאלה 2 נשמרה" in _y("approve_question", id=2)
assert _Y.clean_reply("שאלה 1 נשמרה.\n\n[לעיניך בלבד]\n" + _Y._where(_Y.load(_kt))) == "שאלה 1 נשמרה."
assert _Y.clean_reply("*מקור 2 מתוך 10*\nטקסט") == "*מקור 2 מתוך 10*\nטקסט"
assert "ממתינה" in _y("add_question", text="לא אושרה", by="torani")
assert "שאלה 4 נשמרה" in _y("add_question", text="למה מקשה?", source_n=1)
assert "כהצעה" in _y("add_answer", text="כי אינו מחליד", question_ids=[1, 4], by="learner")
assert "לא בוצע" in _y("add_answer", text="x", question_ids=[9]) and "לא בוצע" in _y("goto_source", source_n=7)
_c = _Y.context(_kt)
assert "שאלה 4 (מקור 1): למה מקשה?" in _c and "מקור 2 מתוך 2" in _c and "שאלות שמורות: 3" in _c and _only("sources", _c)
assert "לא בוצע" in _y("start", topic="אחר", sources=[{"ref": "A 1"}]) and _Y.load(_kt)["topic"] == "זהב"
assert _only("answers", _y("set_stage", stage="answers")) and "מוסכמת" in _y("agree_answer", id=1)
assert "שאלות פתוחות: 2" in _y("status") and _reg.dispatch("sefaria_search", {"query": "זהב"}) == "תוצאות"
assert _only("sheet", _y("set_stage", stage="sheet")) and "חסר summary" in _y("make_sheet")
_r = _y("make_sheet", summary="תמונה שלמה")
_tx = "".join(p_.get_text() for p_ in fitz.open(_r.split("MEDIA:")[1].split("\n")[0].strip()))
assert "2 מקורות, 3 שאלות" in _r and "אושרה" not in _tx, _tx
assert _tx.index("למה מקשה") < _tx.index("למה זהב") < _tx.index("מחליד") < _tx.index("תמונה"), _tx  # by source
from gateway.run import GatewayRunner as _GR
_gr = object.__new__(_GR)
_gr._clear_conversation_scope(_ka, reason="t")
assert _Y.load(_kt)                                           # another chat's /new leaves the study
_gr._clear_conversation_scope(_kt, reason="t")                # what /new calls
assert _Y.load(_kt) is None and _only("collect", _Y.context(_kt))
_csv(_tok)
assert "רק בקבוצה של תורני" in _y("status")
_SF._get_json = lambda url, body=None: ({"versions": [{"text": ["قال"]}]} if "source" in url
                                        else {"versions": [{"text": ["אמר החבר"]}], "heRef": "כוזרי"})
assert "אמר החבר" in _SF.text("Kuzari 1:1") and "قال" not in _SF.text("Kuzari 1:1")  # Hebrew, not Arabic
_SF._get_json = lambda url, body=None: {"versions": [{"text": ["قال"]}]}
assert "לא נמצא טקסט עברי" in _SF.text("Kuzari 1:1")
# /מודל: numbered menu per chat and helper; key and cap kept
_hh = os.environ.get("HERMES_HOME")
os.environ["HERMES_HOME"] = tempfile.mkdtemp()
_tk = os.environ.pop("TORANI_API_KEY", None)
A._menus.clear()
class _Ev:
    def __init__(self, body, chat="t@g.us"):
        self.text = "[רות]\n" + body                     # groups: the sender's name is added
        self.source = type("S", (), {"chat_id": chat})()
        self.raw_message = {"body": body, "chatId": chat}
def _mc(body, key=_kt, chat="t@g.us"): return _aio.run(A.model_command(_Ev(body, chat), key))
assert _mc("שלום") is None and _mc("3") is None            # no menu open: ordinary messages
_menu = _mc("/מודל").split("\n")
assert _menu[0] == "באיזה מודל יענה תורני כאן?" and _menu[1] == "פועל כעת: openai/gpt-6.2-sol"  # Torani's default, no longer on the menu
assert _menu[3].replace(A.RLM, "") == "1. 🔷 DeepSeek v4 Pro" and _menu[-1] == "ענה במספר"
assert len([l for l in _menu if l.startswith(A.RLM)]) == len(A.MODEL_CHOICES)
assert A.is_model_answer({"chatId": "t@g.us", "body": "2"}) and not A.is_model_answer({"chatId": "x@g.us", "body": "2"})
assert _mc("99") is None and _mc("0") is None and _mc("2 שאלות") is None and _mc("2", chat="x@g.us") is None
assert _mc(" 2. ") == "מעכשיו תורני עונה כאן עם 🔷 Mistral Large 4."
assert A.model_for(_kt) == "mistralai/mistral-large-4-0" and A.model_for(_ky) == A.MODELS["yosef"]
assert _mc("3") is None                                    # answered: the menu is closed
os.environ["TORANI_API_KEY"] = "sk-or-torani"              # own key and cap still apply
_m, _r = A.runtime_for(_kt, {"provider": "openrouter"}, A.model_for(_kt))
assert _m == "mistralai/mistral-large-4-0" and _r["api_key"] == "sk-or-torani" and _r["max_tokens"] == A.MAX_TOKENS["torani"]
del os.environ["TORANI_API_KEY"]
assert "יוסף" in _mc("/מודל יוסף", _ka, "g@g.us") and "יוסף" in _mc(str(len(A.MODEL_CHOICES)), _ka, "g@g.us")
assert A.model_for(_ky) == A.MODEL_CHOICES[-1][1] and A.model_for(_ka) is None
_mc("/מודל"); A._menus["t@g.us"] = (_kt, 0)                # an old menu: the number is a message
assert _mc("2") is None
A._menus.clear()
if _hh is None:
    del os.environ["HERMES_HOME"]
else:
    os.environ["HERMES_HOME"] = _hh
if _tk is not None:
    os.environ["TORANI_API_KEY"] = _tk
# A vote reaches Python as the voter's, and voting again for the same option counts
import json as _js, subprocess as _sp
_bjs = (sp / B).read_text()
def _fn(name):
    i = _bjs.index("function " + name + "(")
    return _bjs[i:_bjs.index("\n}\n", i) + 3]
_node = shutil.which("node") or str(pathlib.Path.home() / ".hermes/node/bin/node")
_js_test = """
const messageQueue = [], MAX_QUEUE_SIZE = 100, WHATSAPP_DEBUG = false;
const normalizeWhatsAppId = v => v, recentlySentIds = new Set(['P']);
const _seen = new Set(), recentlyProcessedPollUpdates = { has: x => _seen.has(x), remember: x => _seen.add(x) };
""" + _fn("pollVoteKey") + _fn("enqueuePollUpdateEvent") + """
const vote = (chat, opts, ts) => enqueuePollUpdateEvent({
  key: pollVoteKey({ id: 'P', remoteJid: 'bot@lid', participant: 'bot@lid' }, chat, 'voter@lid'),
  update: { pollUpdates: [{ senderTimestampMs: ts }] }, selectedOptions: opts, aggregation: [] });
vote('voter@lid', ['2. x'], 1); vote('voter@lid', ['2. x'], 1);   // the same vote twice: one event
vote('voter@lid', [], 2); vote('voter@lid', ['2. x'], 3);         // taken back, then chosen again
vote('t@g.us', ['3. y'], 4);
console.log(JSON.stringify(messageQueue));
"""
_votes = _js.loads(_sp.run([_node, "-e", _js_test], capture_output=True, text=True, check=True).stdout)
assert [(v["chatId"], v["senderId"], v["body"][:2]) for v in _votes] == [
    ("voter@lid", "voter@lid", "2."), ("voter@lid", "voter@lid", "[P"),
    ("voter@lid", "voter@lid", "2."), ("t@g.us", "voter@lid", "3.")], _votes
assert _votes[0]["nativeMetadata"]["pollUpdate"]["pollId"] == "P" and _votes[0]["mediaType"] == "poll_update"
print("    self-test ok")
PYEOF
"$PY" -X utf8 "$HERE/test_compare.py"
echo "✅ patches applied — restart: systemctl --user restart hermes-gateway"
