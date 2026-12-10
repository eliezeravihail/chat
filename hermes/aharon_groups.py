"""WhatsApp groups for Aharon and Yosef: two helpers on one number.

In a group allowed by whatsapp.group_allow_from (policy "allowlist"):

- Each helper has its own conversation for the group. Aharon's is the
  group's regular session; Yosef's is the same group with thread_id "yosef",
  which gives it a separate session key, history and cached agent, so both
  can answer at the same time. aharon_souls picks the SOUL from the key.
- route(): a message reaches the helpers it names ("אהרון", "יוסף", in the
  order written), or the one whose message it replies to; a tag of everyone
  (@כולם) goes to both, a bare tag of the bot to Aharon. The helpers it doesn't reach get it as observed context.
- observe(): a message that addresses nobody is observed context for both.
- after_reply(): a reply starts with the helper's name (both write from the
  same number) and is observed context for the other helper.

Observed rows reach the model as context, not as requests: the channel
prompt carries MARKER, which gateway/run.py is patched to recognise.
Commands (/...) are not routed: they go to the group's regular session.
One session per group needs group_sessions_per_user: false.
"""
from datetime import datetime, timezone
import dataclasses
import logging

logger = logging.getLogger(__name__)

# slug -> name in the group. The order here is the order of the default.
HELPERS = {"aharon": "אהרון", "yosef": "יוסף"}
THREAD = {"aharon": None, "yosef": "yosef"}
# A tag of everyone reaches every helper.
ALL_TAGS = ("@כולם", "@everyone", "@all")

MARKER = "observed WhatsApp group context"

GROUP_PROMPT = (
    "You are in a WhatsApp group chat. Each message starts with [sender name].\n"
    f"- {MARKER} may be given in a separate context-only block before the "
    "current message: it is the group's conversation, not necessarily addressed to you.\n"
    "- Two helpers, " + " and ".join(HELPERS.values()) + ", answer in this group "
    "from the same number. Lines starting with [" + "] or [".join(HELPERS.values())
    + "] are their replies. Answer only as yourself.\n"
    "- The current message is addressed to you. Answer it, using the group "
    "context to understand what is going on. Everyone in the group sees your reply."
)


def _who(data):
    return str(data.get("senderName") or data.get("senderId") or "?").strip()


def _text(data):
    body = str(data.get("body") or "").strip()
    if body:
        return body
    kind = str(data.get("mediaType") or "").strip()
    return f"<{kind}>" if kind else ""


def _slug_of(source):
    return "yosef" if getattr(source, "thread_id", None) == THREAD["yosef"] else "aharon"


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


def addressed(adapter, data):
    """Slugs of the helpers this message is for, in the order it names them."""
    if mentions_all(data):
        return list(HELPERS)
    body = str(data.get("body") or "")
    named = sorted((body.find(name), slug) for slug, name in HELPERS.items() if name in body)
    if named:
        return [slug for _, slug in named]
    if adapter._message_is_reply_to_bot(data):
        quoted = str(data.get("quotedText") or "").lstrip()
        for slug, name in HELPERS.items():
            if quoted.startswith(name + ":"):
                return [slug]
    return ["aharon"]


def observe(adapter, data):
    """Store a message that addresses nobody as context for both. Never raises."""
    try:
        if not is_followed_group(adapter, data):
            return
        store = getattr(adapter, "_session_store", None)
        text = _text(data)
        if not store or not text:
            return
        source = adapter.build_source(
            chat_id=str(data.get("chatId") or ""),
            chat_name=data.get("chatName"),
            chat_type="group",
            user_id=data.get("senderId"),
            user_name=data.get("senderName"),
        )
        for slug in HELPERS:
            _append_observed(store, _as(source, slug), f"[{_who(data)}]\n{text}", data.get("messageId"))
    except Exception as exc:
        logger.warning("[whatsapp] could not observe group message: %s", exc)


def route(adapter, data, event):
    """The events to dispatch for one inbound message: one per helper it reaches."""
    if event is None:
        return []
    try:
        if not is_followed_group(adapter, data) or str(data.get("body") or "").lstrip().startswith("/"):
            return [event]
        targets = addressed(adapter, data)
        store = getattr(adapter, "_session_store", None)
        text = _text(data)
        if store and text:
            for slug in HELPERS:
                if slug not in targets:
                    _append_observed(store, _as(event.source, slug), f"[{_who(data)}]\n{text}", data.get("messageId"))
        return [dataclasses.replace(event, source=_as(event.source, slug)) for slug in targets]
    except Exception as exc:
        logger.warning("[whatsapp] group routing failed, answering as Aharon: %s", exc)
        return [event]


def after_reply(runner, source, response):
    """Label a group reply with its helper's name; the other helper observes it."""
    if not response or getattr(source, "chat_type", None) != "group":
        return response
    if getattr(getattr(source, "platform", None), "value", None) != "whatsapp":
        return response
    slug = _slug_of(source)
    name = HELPERS[slug]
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
    return f"[{_who(data)}]\n{body}", GROUP_PROMPT
