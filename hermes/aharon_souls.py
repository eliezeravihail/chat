"""Two helpers in one chat: Aharon and Yosef.

Each chat picks its helper with /אהרון or /יוסף. The history stays the same;
only the SOUL (system prompt) changes. In a group both live at once, each in
its own session, and the session key says who (see aharon_groups.py). Aharon uses ~/.hermes/SOUL.md as
before; Yosef uses ~/.hermes/souls/yosef.md. A new chat starts with Yosef.

Privacy: the choice is stored under a hash of the chat key, and the log
(~/.hermes/logs/souls.log) records only time, hashed chat and helper name.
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
MODELS = {"yosef": "mistralai/mistral-5-flash"}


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
    return "yosef" if k.endswith(":yosef") else "aharon"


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
    if _group_slug(session_key):
        return "בקבוצה כל אחד עונה כשפונים אליו בשם: " + " או ".join(SOULS) + "."
    _set_choice(session_key, slug)
    return f"מעכשיו מדבר איתך {name}."


def model_for(session_key):
    """The model for this chat's helper, or None for the config default."""
    if not session_key:
        return None
    return MODELS.get(choice(session_key))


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
