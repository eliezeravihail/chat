#!/usr/bin/env python3
"""Ensure the Hermes config is correct for a shared, multi-user WhatsApp bot.

Three things, all idempotent and non-destructive:

1. PRIVACY — ``agent.disabled_toolsets`` disables the toolsets that can leak one
   user's data into another user's chat:
     - ``session_search`` — searches / recalls across ALL stored sessions with
       NO per-user filter (even across profiles). On a multi-user bot this lets
       the model surface another person's conversation when asked "what do you
       know about me". Per-user session isolation does NOT stop this, because the
       tool reads the raw session store directly.
     - ``memory`` — persistent "personal notes + user profile" memory. Same risk.
   ``agent.disabled_toolsets`` is a global denylist that wins over every
   per-platform allowlist. This does NOT remove conversation continuity — the
   ongoing transcript is part of the session, not the ``memory`` toolset.

2. GROUPS — never ``group_policy: open``: it stops the gateway from starting
   unless the bot answers everyone. If found, it is removed with the mention
   keys that went with it. Groups are answered with ``group_policy: allowlist``
   + the group JIDs in ``group_allow_from``, ``require_mention: true`` and
   ``mention_patterns: ["אהרון"]`` (see patch 9 in patch-hermes.sh). That
   setting is per machine and is kept as is.

3. VOICE NOTES — fills in ``stt`` defaults (provider groq, Hebrew, full
   whisper-large-v3, transcripts echoed back to the chat) so inbound WhatsApp
   voice messages are transcribed. Only MISSING keys are added; an explicit
   value (e.g. a different provider) is respected, never overwritten.

Usage:
    python ensure-private-config.py /path/to/config.yaml

Safe by design: on any error (PyYAML missing, unparseable file, write failure)
it prints a note and exits 0 without changing anything, so it can never break a
running bot's config.
"""
import sys

# Toolsets that must never be active on a shared, multi-user bot. The first two
# are the privacy-critical ones; browser/spotify/web are heavy/irrelevant and kept
# off too; the last four act on the host itself, which a chat bot never needs.
# Keep in sync with disabled_toolsets in setup-hermes-vm.sh.
DISABLE = [
    "session_search", "memory", "browser", "spotify", "web",
    "terminal", "file", "code_execution", "computer_use",
]

# The bot's name — added to WhatsApp mention patterns so it responds in a group
# when addressed by name, not only when @mentioned.
BOT_NAME = "אהרון"

# Voice-note transcription defaults (see setup-hermes-vm.sh for the rationale).
# Groq = free tier, good Hebrew; full large-v3 beats turbo on Hebrew. Never
# 'local' on a free-tier VM. Applied only where the key is absent.
STT_DEFAULTS = {
    "enabled": True,
    "echo_transcripts": True,
    "provider": "groq",
    "language": "he",
}
STT_GROQ_DEFAULTS = {"model": "whisper-large-v3", "language": "he"}


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: ensure-private-config.py <config.yaml>")
        return 0
    path = sys.argv[1]

    try:
        import yaml
    except Exception:
        print("PyYAML unavailable — skipping privacy-config enforcement")
        return 0

    try:
        with open(path) as f:
            data = yaml.safe_load(f) or {}
    except FileNotFoundError:
        data = {}
    except Exception as exc:  # unparseable → do not touch it
        print(f"could not parse {path} ({exc}) — skipping")
        return 0

    if not isinstance(data, dict):
        print("config root is not a mapping — skipping")
        return 0

    changed = False

    # --- 1. privacy denylist -------------------------------------------------
    agent = data.get("agent")
    if not isinstance(agent, dict):
        agent = {}
    disabled = agent.get("disabled_toolsets")
    if not isinstance(disabled, list):
        disabled = []
    for name in DISABLE:
        if name not in disabled:
            disabled.append(name)
            changed = True
    agent["disabled_toolsets"] = disabled
    data["agent"] = agent

    # --- 2. WhatsApp group settings — never `group_policy: open`.
    # `open` makes Hermes REFUSE TO START unless WHATSAPP_ALLOW_ALL_USERS is
    # enabled (which would answer everyone — unsafe). That crash-loops the gateway
    # and takes the whole bot offline. So drop `open`, and the mention keys that
    # only went with it. `allowlist` + specific group JIDs in group_allow_from is
    # the supported way to answer in groups (see patch 9) and is kept as is.
    wa = data.get("whatsapp")
    if isinstance(wa, dict):
        if str(wa.get("group_policy", "")).lower() == "open":
            for k in ("group_policy", "require_mention", "mention_patterns"):
                if k in wa:
                    del wa[k]
                    changed = True
        if wa:
            data["whatsapp"] = wa
        elif "whatsapp" in data:
            del data["whatsapp"]
            changed = True

    # --- 3. persistent memory / user profile — DISABLE on a shared bot.
    # Separate from the `memory` toolset above: Hermes keeps a GLOBAL profile it
    # extracts and stores to ~/.hermes/memories/USER.md (and MEMORY.md) and
    # INJECTS into the system prompt at the start of every session. It is ONE
    # file for ALL users, so on a multi-user bot it MIXES people's facts — and
    # because it's stored (not part of the conversation) it SURVIVES /new. Both
    # flags must be false; the CI also clears the already-contaminated files.
    mem = data.get("memory")
    if not isinstance(mem, dict):
        mem = {}
    for k in ("memory_enabled", "user_profile_enabled"):
        if mem.get(k) is not False:
            mem[k] = False
            changed = True
    data["memory"] = mem

    # --- 4. voice notes — fill in missing stt defaults (never overwrite). ---
    stt = data.get("stt")
    if not isinstance(stt, dict):
        stt = {}
    for k, v in STT_DEFAULTS.items():
        if k not in stt:
            stt[k] = v
            changed = True
    groq = stt.get("groq")
    if not isinstance(groq, dict):
        groq = {}
    for k, v in STT_GROQ_DEFAULTS.items():
        if k not in groq:
            groq[k] = v
            changed = True
    stt["groq"] = groq
    data["stt"] = stt

    if not changed:
        print(
            f"config already correct — disabled_toolsets = {disabled}; "
            f"no whatsapp group_policy open; memory/user_profile disabled; "
            f"stt provider = {stt.get('provider')}"
        )
        return 0

    try:
        with open(path, "w") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    except Exception as exc:
        print(f"could not write {path} ({exc}) — skipping")
        return 0

    print(
        f"config updated — disabled_toolsets = {disabled}; "
        f"no whatsapp group_policy open (it breaks gateway startup); "
        f"memory.memory_enabled/user_profile_enabled = false; "
        f"stt provider = {stt.get('provider')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
