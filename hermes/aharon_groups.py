"""WhatsApp groups for Aharon and Yosef: two helpers on one number.

In a group allowed by whatsapp.group_allow_from (policy "allowlist", with
require_mention: false so every message reaches route()):

- Each helper has its own conversation for the group. Aharon's is the
  group's regular session; Yosef's is the same group with thread_id "yosef",
  which gives it a separate session key, history and cached agent, so both
  can answer at the same time. aharon_souls picks the SOUL from the key.
- route() decides who a message is for. Certain cases are rules: a tag of
  everyone (@כולם) goes to both; a reply to a helper's message goes to that
  helper, unless it names the other one; and what the person a helper just
  answered writes next goes to that helper, with no need to use "reply"
  (in_conversation). Everything else, a reply to a person's message included (it is
  usually talk with that person), is read in context, with the quoted
  message, by a free router model (Groq), which answers aharon /
  yosef / both / none, and none when unsure. If it fails or takes more than
  ROUTER_DEADLINE (1 second), names in the message decide, as before.
- A message reaches the helpers it is for; the others, and both when it is
  for nobody, get it as observed context.
- after_reply(): a reply starts with the helper's name (both write from the
  same number) and is observed context for the other helper.

Observed rows reach the model as context, not as requests: the channel
prompt carries MARKER, which gateway/run.py is patched to recognise.
Commands (/...) are not routed: they go to the group's regular session, and
so does a number answering a /מודל menu (aharon_souls.is_model_answer).
/new there starts both helpers over (reset_others).
One session per group needs group_sessions_per_user: false.

Torani, a third helper, lives alone in its own groups: the group ids listed
in TORANI_GROUPS (comma-separated, in ~/.hermes/.env; each must also be in
whatsapp.group_allow_from). There every message, commands included, goes to
Torani's session (thread_id "torani"), with no router and no name label.
Aharon and Yosef never answer or observe there, and Torani is nowhere else.

Privacy: the router sees only the recent lines of this group, kept in memory
(lost on restart). ~/.hermes/logs/router.log records only time, decision,
how it was made and the latency, never the text.
"""
from collections import deque
from datetime import datetime, timezone
import asyncio
import dataclasses
import json
import logging
import os
import pathlib
import re
import time
import urllib.request

logger = logging.getLogger(__name__)

# slug -> name in the group. The order here is the order of "both".
HELPERS = {"aharon": "אהרון", "yosef": "יוסף"}
THREAD = {"aharon": None, "yosef": "yosef", "torani": "torani"}
TORANI = "torani"
# A tag of everyone reaches every helper.
ALL_TAGS = ("@כולם", "@everyone", "@all")

MARKER = "observed WhatsApp group context"

GROUP_PROMPT = (
    "You are in a WhatsApp group chat. Each message starts with [date and time] "
    "[sender name].\n"
    f"- {MARKER}: a block headed [Group messages - context only] may come before "
    "a message headed [Addressed to you]. It holds the group's messages written "
    "since the previous addressed message, in order. They are not necessarily "
    "addressed to you.\n"
    "- Two helpers, " + " and ".join(HELPERS.values()) + ", answer in this group "
    "from the same number. Lines starting with [" + "] or [".join(HELPERS.values())
    + "] are their replies. Answer only as yourself.\n"
    "- The current message is addressed to you. Answer it, using the group "
    "context to understand what is going on. Everyone in the group sees your reply.\n"
    "- Answer the person who sent the current message. What another person told "
    "in the group is that person's story, even when it sounds similar."
)

TORANI_PROMPT = (
    "You are in a WhatsApp group chat. Each message starts with [sender name].\n"
    f"- {MARKER} may be given in a separate context-only block before the "
    "current message.\n"
    "- You are the only helper in this group, and every message is for you. "
    "Everyone in the group sees your reply.\n"
    "- Answer the person who sent the current message."
)


def torani_groups():
    """The group ids where Torani lives (TORANI_GROUPS)."""
    return {g.strip() for g in (_key("TORANI_GROUPS") or "").split(",") if g.strip()}


def is_torani_group(chat_id):
    return bool(chat_id) and str(chat_id) in torani_groups()


# --- router model --------------------------------------------------------
ROUTER_PROMPT = (
    "You route messages in a Hebrew WhatsApp group. Two AI helpers live in the group: "
    "אהרון (aharon) and יוסף (yosef). The rest are people.\n"
    "Read the recent conversation and decide who the CURRENT message is addressed to.\n"
    '- "aharon" or "yosef": the message speaks to that helper (by name, by "אתה"/"you" '
    "right after that helper spoke, or by continuing a conversation with them).\n"
    "- both: it speaks to both helpers.\n"
    "- none: it is people talking among themselves, or it only talks ABOUT a helper. "
    "A name in the third person is not addressing. A reply to a person's message "
    "is talk with that person unless it clearly speaks to a helper.\n"
    "When unsure, answer none.\n"
    'Reply with JSON only: {"to": ["aharon"] | ["yosef"] | ["aharon","yosef"] | []}'
)
ROUTERS = (  # tried in order; the first that answers decides. Free only.
    # gpt-oss reasons before it answers: keep that short, and leave it room
    ("groq", "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", "openai/gpt-oss-120b", 2,
     {"reasoning_effort": "low"}),
)
# The router gets this long, in seconds; after that, names decide (by_names).
ROUTER_DEADLINE = 1.0
CONTEXT_LINES = 12

_recent = {}               # chat_id -> deque of "[name] text"

# Whoever a helper just answered is in conversation with it: the next message
# is the answer, until someone else speaks or this long passes (seconds).
TURN_SECONDS = 30 * 60
_asked = {}                # (chat_id, slug) -> sender the helper is answering
_turn = {}                 # chat_id -> (slug, sender, time of the helper's reply)


def _remember_line(chat_id, line):
    _recent.setdefault(chat_id, deque(maxlen=CONTEXT_LINES)).append(line[:400])




def _ask(url, key, model, timeout, extra, context, current, tagged):
    hint = "\n(The message tags the helpers' WhatsApp number.)" if tagged else ""
    body = {
        **extra,
        "model": model,
        "temperature": 0,
        "max_tokens": 1500,
        "messages": [
            {"role": "system", "content": ROUTER_PROMPT},
            {"role": "user", "content": "Recent conversation:\n" + ("\n".join(context) or "(none)")
             + "\n\nCURRENT message:\n" + current + hint},
        ],
    }
    # Groq's edge refuses Python's default User-Agent (error 1010).
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Authorization": "Bearer " + key, "Content-Type": "application/json",
        "User-Agent": "group-router/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = json.load(r)["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", text, re.S)
    to = json.loads(m.group(0)).get("to") if m else None
    if not isinstance(to, list) or any(s not in HELPERS for s in to):
        raise ValueError("router answered out of format")
    return [s for s in HELPERS if s in to]


def _home():
    return pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")


def _key(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in (_home() / ".env").read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return None


def classify(context, current, tagged):
    """(slugs, how) from the first router model that answers, or (None, error)."""
    errors = []
    for name, url, key_env, model, timeout, extra in ROUTERS:
        key = _key(key_env)
        if not key:
            continue
        try:
            return _ask(url, key, model, timeout, extra, context, current, tagged), name
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}")
    return None, "; ".join(errors) or "no router key"


_classify = classify  # replaced in the self-test


def _log(decision, how, seconds):
    try:
        log = _home() / "logs" / "router.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "to": decision, "how": how,
                                "s": round(seconds, 2)}) + "\n")
    except Exception:
        pass


# --- helpers --------------------------------------------------------------
def _who(data):
    return str(data.get("senderName") or data.get("senderId") or "?").strip()


def _text(data):
    body = str(data.get("body") or "").strip()
    if body:
        return body
    kind = str(data.get("mediaType") or "").strip()
    return f"<{kind}>" if kind else ""


def _slug_of(source):
    thread = getattr(source, "thread_id", None)
    return next((s for s, t in THREAD.items() if t and t == thread), "aharon")


def _as(source, slug):
    return dataclasses.replace(source, thread_id=THREAD[slug])


def _append_observed(store, source, content, message_id=None):
    entry = store.get_or_create_session(source)
    row = {
        "role": "user",
        "content": content,
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "observed": True,
    }
    if message_id:
        row["message_id"] = str(message_id)
    store.append_to_transcript(entry.session_id, row)


def is_followed_group(adapter, data):
    if not data.get("isGroup") or data.get("fromMe"):
        return False
    return adapter._is_group_allowed(str(data.get("chatId") or ""))


def mentions_all(data):
    """A tag of everyone: WhatsApp's own flag (bridge: mentionsAll), or typed out."""
    if data.get("mentionsAll"):
        return True
    body = str(data.get("body") or "").lower()
    return any(tag in body for tag in ALL_TAGS)


def _bare(jid):
    """'972…:19@s.whatsapp.net' / '270…@lid' -> the number alone."""
    return re.split(r"[:@]", str(jid or "").strip(), maxsplit=1)[0]


def _bot_numbers(data):
    return {n for n in (_bare(b) for b in data.get("botIds") or []) if n}


# The stock checks (_message_is_reply_to_bot / _message_mentions_bot) never
# match: the bridge turns the bot's own "num:19@lid" into "num@19@lid", while a
# quoted or tagged participant arrives as "num@lid". Compare numbers instead.
def replies_to_helper(data):
    quoted = _bare(data.get("quotedParticipant"))
    return bool(quoted) and quoted in _bot_numbers(data)


def tags_helper(data):
    return bool(_bot_numbers(data) & {_bare(m) for m in data.get("mentionedIds") or []})


def in_conversation(data):
    """The helper that just answered this sender, or None."""
    chat_id = str(data.get("chatId") or "")
    slug, sender, at = _turn.get(chat_id) or (None, None, 0)
    if not slug:
        return None
    if sender != _bare(data.get("senderId")) or time.time() - at > TURN_SECONDS:
        _turn.pop(chat_id, None)
        return None
    body = str(data.get("body") or "")
    if any(name in body for s, name in HELPERS.items() if s != slug):
        return None
    if data.get("quotedParticipant") and not replies_to_helper(data):
        return None                                  # a reply to a person
    if {_bare(m) for m in data.get("mentionedIds") or []} - _bot_numbers(data):
        return None                                  # tags a person
    return slug


def by_rule(adapter, data):
    """The helpers a message is certainly for, or None when it needs reading."""
    if mentions_all(data):
        return list(HELPERS)
    if replies_to_helper(data):
        quoted = str(data.get("quotedText") or "").lstrip()
        body = str(data.get("body") or "")
        for slug, name in HELPERS.items():
            if quoted.startswith(name + ":"):
                # It names the other helper ("יוסף?" on Aharon's message): read it.
                if any(n in body for s, n in HELPERS.items() if s != slug):
                    return None
                return [slug]
    slug = in_conversation(data)
    if slug:
        return [slug]
    # A reply to a person's message is not a rule, even when that message was
    # for a helper: it is usually talk with that person. The router reads it.
    return None


def by_names(adapter, data):
    """Fallback when no router answers: names in the message, in order."""
    body = str(data.get("body") or "")
    named = sorted((body.find(name), slug) for slug, name in HELPERS.items() if name in body)
    if named:
        return [slug for _, slug in named]
    if replies_to_helper(data) or tags_helper(data):
        return ["aharon"]
    return []


async def addressed(adapter, data):
    """(slugs, how): who a message is for."""
    ruled = by_rule(adapter, data)
    if ruled is not None:
        return ruled, "rule"
    chat_id = str(data.get("chatId") or "")
    tagged = tags_helper(data)
    context = list(_recent.get(chat_id, ()))
    current = f"[{_who(data)}] {_text(data)}"
    quoted = str(data.get("quotedText") or "").strip()
    if quoted:
        author = "a helper's" if replies_to_helper(data) else "a person's"
        current += f"\n(This is a reply to {author} message: «{quoted[:200]}»)"
    try:
        slugs, how = await asyncio.wait_for(
            asyncio.to_thread(_classify, context, current, tagged), ROUTER_DEADLINE)
    except asyncio.TimeoutError:
        slugs, how = None, "router too slow"
    if slugs is None:
        return by_names(adapter, data), f"names ({how})"
    if tagged and not slugs:
        slugs = ["aharon"]  # the number was tagged: someone is being asked
    return slugs, how


# --- entry points (patched into the WhatsApp adapter and gateway/run.py) ---
def observe(adapter, data):
    """Store a message that reached no helper as context for both. Never raises."""
    try:
        if not is_followed_group(adapter, data):
            return
        store = getattr(adapter, "_session_store", None)
        text = _text(data)
        if not store or not text:
            return
        torani = is_torani_group(data.get("chatId"))
        if not torani:
            _remember_line(str(data.get("chatId") or ""), f"[{_who(data)}] {text}")
        source = adapter.build_source(
            chat_id=str(data.get("chatId") or ""),
            chat_name=data.get("chatName"),
            chat_type="group",
            user_id=data.get("senderId"),
            user_name=data.get("senderName"),
        )
        for slug in ([TORANI] if torani else HELPERS):
            _append_observed(store, _as(source, slug), f"[{_who(data)}]\n{text}", data.get("messageId"))
    except Exception as exc:
        logger.warning("[whatsapp] could not observe group message: %s", exc)


async def route(adapter, data, event):
    """The events to dispatch for one inbound message: one per helper it is for."""
    if event is None:
        return []
    if data.get("isGroup") and is_torani_group(data.get("chatId")):
        return [dataclasses.replace(event, source=_as(event.source, TORANI))]
    try:
        if not is_followed_group(adapter, data) or str(data.get("body") or "").lstrip().startswith("/"):
            return [event]
        from gateway import aharon_souls
        if aharon_souls.is_model_answer(data):   # a number for /מודל: not for the router
            return [event]
        started = time.time()
        targets, how = await addressed(adapter, data)
        _log(targets, how, time.time() - started)
        for slug in targets:
            _asked[(str(data.get("chatId") or ""), slug)] = _bare(data.get("senderId"))
        text = _text(data)
        _remember_line(str(data.get("chatId") or ""), f"[{_who(data)}] {text}")
        store = getattr(adapter, "_session_store", None)
        if store and text:
            for slug in HELPERS:
                if slug not in targets:
                    _append_observed(store, _as(event.source, slug), f"[{_who(data)}]\n{text}", data.get("messageId"))
        return [dataclasses.replace(event, source=_as(event.source, slug)) for slug in targets]
    except Exception as exc:
        logger.warning("[whatsapp] group routing failed, answering as Aharon: %s", exc)
        return [event]


async def reset_others(runner, event):
    """/new reaches the group's regular session; start the other helpers over too."""
    source = event.source
    if getattr(source, "chat_type", None) != "group" or _slug_of(source) != "aharon":
        return
    if getattr(getattr(source, "platform", None), "value", None) != "whatsapp":
        return
    _recent.pop(str(source.chat_id), None)
    _turn.pop(str(source.chat_id), None)
    for slug in HELPERS:
        if slug != "aharon":
            await runner._handle_reset_command(
                dataclasses.replace(event, source=_as(source, slug)))


def after_reply(runner, source, response):
    """Label a group reply with its helper's name; the other helper observes it."""
    if not response or getattr(source, "chat_type", None) != "group":
        return response
    if getattr(getattr(source, "platform", None), "value", None) != "whatsapp":
        return response
    slug = _slug_of(source)
    if slug not in HELPERS:
        from plugins.sefaria import study
        return study.clean_reply(response)  # Torani is alone in its group: no label, nobody to share with
    name = HELPERS[slug]
    _remember_line(str(source.chat_id), f"[{name}] {response}")
    asked = _asked.get((str(source.chat_id), slug))
    if asked:
        _turn[str(source.chat_id)] = (slug, asked, time.time())
    try:
        store = getattr(runner, "session_store", None)
        if store:
            for other in HELPERS:
                if other != slug:
                    _append_observed(store, _as(source, other), f"[{name}]\n{response}")
    except Exception as exc:
        logger.warning("[whatsapp] could not share a reply with the other helper: %s", exc)
    return f"{name}:\n{response}"


def attribute(data, body):
    """(body, channel_prompt) for a message that reached the bot."""
    if not data.get("isGroup") or body.startswith("/"):
        return body, None
    if is_torani_group(data.get("chatId")):
        return f"[{_who(data)}]\n{body}", TORANI_PROMPT
    return f"[{_who(data)}]\n{body}", GROUP_PROMPT
