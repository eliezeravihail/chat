"""The changes Aharon needs in the installed hermes-agent (0.19.0).

Each patch() is an exact replacement: the anchor must appear in the file, or
the build stops. install_patches.py runs this on a COPY of the package, tests
the copy (selftest.py, test_*.py) and only then installs it. What each
change is for: the numbered list in patch-hermes.sh, and the comment above each.
"""
MODULES = ["aharon_guard.py", "aharon_souls.py", "aharon_docs.py", "aharon_groups.py",
           "aharon_compare.py", "aharon_hebrew.py"]     # copied into gateway/
PLUGINS = ["sefaria"]               # copied into plugins/ (Torani's tools)


def apply(patch):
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
        "                # Aharon: no foreign reply to someone who writes Hebrew (aharon_hebrew.py)\n"
        "                try:\n"
        "                    from gateway import aharon_hebrew\n"
        "                    response = await aharon_hebrew.after_reply(\n"
        "                        self, session_key, agent_result.get('session_id') or session_entry.session_id,\n"
        "                        agent_result, response)\n"
        "                except Exception:\n"
        "                    logger.warning('reply language check failed', exc_info=True)\n"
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
