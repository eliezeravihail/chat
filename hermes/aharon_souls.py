"""Helpers on one number: Aharon and Yosef, and Torani in its own groups.

Each chat picks its helper with /אהרון or /יוסף. The history stays the same;
only the SOUL (system prompt) changes. In a group both live at once, each in
its own session, and the session key says who (see aharon_groups.py). Aharon uses ~/.hermes/SOUL.md as
before; Yosef uses ~/.hermes/souls/yosef.md. A new chat starts with Yosef.

Privacy: the choice is stored under a hash of the chat key, and the log
(~/.hermes/logs/souls.log) records only time, hashed chat and helper name.

Torani (~/.hermes/souls/torani.md) lives only in the groups listed in
TORANI_GROUPS (see aharon_groups.py). It has no /command: a private chat
can't pick it. It is the only helper with the Sefaria tools (toolsets_for).
"""
import hashlib
import json
import os
import pathlib
import time

# command word -> slug. "aharon" means the regular SOUL.md.
SOULS = {"אהרון": "aharon", "יוסף": "yosef"}
DEFAULT = "yosef"
# Model per helper (OpenRouter id). A helper not listed uses model.default
# from config.yaml. Picked by blind comparison on real chats (2026-12-19).
MODELS = {"yosef": "mistralai/mistral-5-flash",
          # Torani searches widely and writes long, sourced answers: a strong model.
          "torani": "openai/gpt-6.2-sol"}
# Output cap per helper (tokens). Without one OpenRouter reserves credit for
# the model's full output (128k) on every call and refuses (402) once the
# balance is low, and Hermes falls back to a weaker model mid-answer.
MAX_TOKENS = {"torani": 8000}
# /מודל: anyone in the chat picks the model for its helper from a poll (or a
# numbered reply). The choice is stored per chat and helper in
# souls/models.json and returned by model_for(), so runtime_for() still adds
# the helper's own key and cap (a Hermes /model override would bypass them).
# Three tiers, top to free; every id passed a tool-call test (2026-12-19).
MODEL_CHOICES = [("💎 GPT-6.2 Sol", "openai/gpt-6.2-sol"),
                 ("💎 Sonnet 5.5", "anthropic/claude-sonnet-5.5"),
                 ("🔷 DeepSeek v4 Pro", "deepseek/deepseek-v4-pro-0813"),
                 ("🔷 Mistral Large 4", "mistralai/mistral-large-4-0"),
                 ("🔷 Tencent HY4", "tencent/hy4"),
                 ("🔷 Nemotron 3 Ultra", "nvidia/nemotron-3-ultra-550b-a55b"),
                 ("🔷 DeepSeek v4.1 Flash", "deepseek/deepseek-v4.1-flash"),  # Aharon's model
                 ("🔷 Mistral 5 Flash", "mistralai/mistral-5-flash"),        # Yosef's model
                 ("🆓 Nemotron 3.5 Super", "nvidia/nemotron-3.5-super-vl:free"),
                 ("🆓 GLM 5.3", "z-ai/glm-5.3:free"),
                 ("🆓 Nemotron 3.5 Lightning", "nvidia/nemotron-3.5-lightning:free")]
MODEL_COMMAND = "/מודל"
NAMES = {"aharon": "אהרון", "yosef": "יוסף", "torani": "תורני"}
MENU_TTL = 600  # seconds a numbered reply to a /מודל menu counts
# A group session key ends with ":<thread>" for every helper but Aharon.
GROUP_THREADS = ("yosef", "torani")
# Toolsets that only some helpers get. Everyone else has them turned off.
TOOLSETS = {"torani": ["sefaria"]}


def _home():
    return pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")


def _key(session_key):
    return hashlib.sha256(str(session_key).encode("utf-8")).hexdigest()[:16]


def _choices_path():
    return _home() / "souls" / "choice.json"


def _load():
    try:
        return json.loads(_choices_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _group_slug(session_key):
    """In a group each helper has its own session (see aharon_groups): the key says who."""
    k = str(session_key)
    if ":group:" not in k:
        return None
    for slug in GROUP_THREADS:
        if k.endswith(":" + slug):
            return slug
    return "aharon"


def choice(session_key):
    return _group_slug(session_key) or _load().get(_key(session_key), DEFAULT)


def _set_choice(session_key, slug):
    d = _load()
    d[_key(session_key)] = slug
    p = _choices_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, p)
    try:
        log = _home() / "logs" / "souls.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "chat": _key(session_key)[:8], "soul": slug}) + "\n")
    except Exception:
        pass


def maybe_switch(text, session_key):
    """If text is /אהרון or /יוסף, store the choice and return the reply; else None."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    name = t[1:].strip()
    slug = SOULS.get(name)
    if slug is None:
        return None
    if slug != "aharon" and not (_home() / "souls" / f"{slug}.md").exists():
        return None
    if _group_slug(session_key) == "torani":
        return "בקבוצה הזו עונה רק תורני."
    if _group_slug(session_key):
        return "בקבוצה כל אחד עונה כשפונים אליו בשם: " + " או ".join(SOULS) + "."
    _set_choice(session_key, slug)
    return f"מעכשיו מדבר איתך {name}."


def model_for(session_key):
    """The model for this chat's helper, or None for the config default."""
    if not session_key:
        return None
    slug = choice(session_key)
    return _load_models().get(_model_key(session_key, slug)) or MODELS.get(slug)


# --- /מודל ---------------------------------------------------------------
def _models_path():
    return _home() / "souls" / "models.json"


def _load_models():
    try:
        return json.loads(_models_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _model_key(session_key, slug):
    return _key(f"{session_key}|{slug}")


def set_model(session_key, model):
    """Store the model for this chat's current helper (hashed key, like choice.json)."""
    slug = choice(session_key)
    d = _load_models()
    d[_model_key(session_key, slug)] = model
    p = _models_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, p)
    try:
        log = _home() / "logs" / "souls.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "chat": _key(session_key)[:8],
                                "soul": slug, "model": model}) + "\n")
    except Exception:
        pass


def _default_model():
    """model.default from config.yaml, for a helper with no model of its own."""
    try:
        import yaml
        cfg = yaml.safe_load((_home() / "config.yaml").read_text(encoding="utf-8")) or {}
        m = cfg.get("model")
        return m.get("default") if isinstance(m, dict) else m
    except Exception:
        return None


# Polls and numbered menus waiting for the owner's answer (in memory: lost on restart).
_polls = {}   # poll id -> (chat id, session key, time)
_menus = {}   # chat id -> (session key, time)


def _target(text, session_key):
    """The session key /מודל is about: "/מודל יוסף" in a group means Yosef's."""
    rest = text.strip()[len(MODEL_COMMAND):].strip()
    if rest and _group_slug(session_key) == "aharon":
        for slug, name in NAMES.items():
            if rest == name and slug in GROUP_THREADS and slug != "torani":
                return f"{session_key}:{slug}"
    return session_key


def model_menu(session_key):
    """(question, options) for this chat's helper; the current model is marked."""
    current = model_for(session_key) or _default_model()
    name = NAMES.get(choice(session_key), "")
    options = [f"{i}. {label}" + (" ✓ פועל כעת" if model == current else "")
               for i, (label, model) in enumerate(MODEL_CHOICES, 1)]
    now = next((label for label, model in MODEL_CHOICES if model == current), current or "ברירת המחדל")
    question = (f"באיזה מודל יענה {name} כאן?\nפועל כעת: {now}"
                f"\n(אפשר גם לענות במספר 1–{len(options)})")
    return question, options


def _pick(session_key, index):
    label, model = MODEL_CHOICES[index]
    set_model(session_key, model)
    return f"מעכשיו {NAMES.get(choice(session_key), '')} עונה כאן עם {label}."


def _body(event):
    raw = getattr(event, "raw_message", None)
    if isinstance(raw, dict) and raw.get("body") is not None:
        return str(raw.get("body"))
    return str(getattr(event, "text", "") or "")


def is_model_answer(data):
    """True for a vote on our /מודל poll, or a numbered reply to an open menu.

    aharon_groups.route() sends these to the group's regular session unrouted.
    """
    try:
        upd = ((data.get("nativeMetadata") or {}).get("pollUpdate") or {})
        if upd.get("pollId") in _polls:
            return True
        menu = _menus.get(str(data.get("chatId") or ""))
        body = str(data.get("body") or "").strip()
        return bool(menu and body.isdigit() and time.time() - menu[1] < MENU_TTL)
    except Exception:
        return False


async def model_command(runner, event, session_key):
    """Handle /מודל and its answers. A reply text, "" (handled, say nothing) or None.

    No eviction: the model is part of the cached agent's signature, so the
    next turn builds a new agent (and a running reply is left alone)."""
    text = _body(event).strip()
    source = getattr(event, "source", None)
    chat_id = str(getattr(source, "chat_id", "") or "")
    raw = getattr(event, "raw_message", None)
    raw = raw if isinstance(raw, dict) else {}
    upd = ((raw.get("nativeMetadata") or {}).get("pollUpdate") or {})
    poll_id = upd.get("pollId")
    if poll_id and poll_id in _polls:                    # a vote on our poll
        _, target, _t = _polls[poll_id]
        chosen = [str(o) for o in (upd.get("selectedOptions") or [])]
        if not chosen:
            return ""                                    # a vote taken back
        num = chosen[0].split(".", 1)[0].strip()
        if not num.isdigit() or not 1 <= int(num) <= len(MODEL_CHOICES):
            return ""
        _menus.pop(chat_id, None)
        return _pick(target, int(num) - 1)
    menu = _menus.get(chat_id)
    if menu and text.isdigit() and time.time() - menu[1] < MENU_TTL:   # a numbered reply
        if not 1 <= int(text) <= len(MODEL_CHOICES):
            return f"צריך מספר בין 1 ל־{len(MODEL_CHOICES)}."
        _menus.pop(chat_id, None)
        return _pick(menu[0], int(text) - 1)
    if text != MODEL_COMMAND and not text.startswith(MODEL_COMMAND + " "):
        return None
    target = _target(text, session_key)
    question, options = model_menu(target)
    _menus[chat_id] = (target, time.time())
    try:
        adapter = runner.adapters.get(source.platform)
        result = await adapter.send_poll(chat_id, question, options, selectable_count=1)
        if getattr(result, "success", False) and getattr(result, "message_id", None):
            _polls[result.message_id] = (chat_id, target, time.time())
            return ""
    except Exception:
        pass
    return question + "\n" + "\n".join(options)        # no poll: a numbered menu


def toolsets_for(session_key, enabled, disabled):
    """(enabled, disabled) toolsets for this chat's helper.

    A toolset in TOOLSETS is on only for its helpers: added to their enabled
    list, and removed from everyone else's and added to their disabled list.
    """
    slug = choice(session_key) if session_key else None
    enabled = list(enabled or [])
    disabled = list(disabled or [])
    for slug_, names in TOOLSETS.items():
        for name in names:
            if slug == slug_:
                enabled = enabled if name in enabled else enabled + [name]
                disabled = [d for d in disabled if d != name]
            else:
                enabled = [e for e in enabled if e != name]
                disabled = disabled if name in disabled else disabled + [name]
    return sorted(enabled), (disabled or None)


def _env_key(name):
    """A key from the environment or ~/.hermes/.env, or None."""
    if os.environ.get(name):
        return os.environ[name].strip()
    try:
        for line in (_home() / ".env").read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'") or None
    except Exception:
        pass
    return None


def runtime_for(session_key, runtime, model):
    """(model, runtime) with this helper's own API key, if it has one.

    <SLUG>_API_KEY in ~/.hermes/.env (e.g. TORANI_API_KEY) gives a helper its
    own key and bill, and MAX_TOKENS its output cap (unless config sets one).
    An Anthropic key (sk-ant-...) calls Anthropic directly,
    with the model id in Anthropic's form; any other key replaces the key of
    the configured provider (OpenRouter). No key: unchanged.
    """
    if not session_key:
        return model, runtime
    slug = choice(session_key)
    cap = MAX_TOKENS.get(slug)
    if cap and not (runtime or {}).get("max_tokens"):
        runtime = dict(runtime or {}, max_tokens=cap)
    key = _env_key(f"{slug.upper()}_API_KEY")
    if not key:
        return model, runtime
    runtime = dict(runtime or {})
    runtime["credential_pool"] = None
    if key.startswith("sk-ant-"):
        runtime.update(provider="anthropic", api_mode="anthropic_messages",
                       base_url="https://api.anthropic.com", api_key=key)
        m = str(model or "")
        if m.startswith("anthropic/"):
            m = m.split("/", 1)[1].replace(".", "-")
        return m, runtime
    runtime["api_key"] = key
    return model, runtime


def soul_for(agent):
    """The SOUL text for this agent's chat, or None to use the regular SOUL.md."""
    key = getattr(agent, "_gateway_session_key", None)
    if not key:
        return None
    slug = choice(key)
    if slug == "aharon":
        return None
    p = _home() / "souls" / f"{slug}.md"
    try:
        return p.read_text(encoding="utf-8").strip() or None
    except Exception:
        return None


def outdated(agent):
    """True when this agent's cached system prompt lacks the current SOUL text."""
    prompt = getattr(agent, "_cached_system_prompt", None)
    if not prompt or not getattr(agent, "_gateway_session_key", None):
        return False
    soul = soul_for(agent)
    if soul is None:
        from agent.prompt_builder import load_soul_md
        soul = load_soul_md()
    return bool(soul) and soul not in prompt
