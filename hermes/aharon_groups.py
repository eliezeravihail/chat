"""WhatsApp groups for Aharon: follow the whole conversation, answer when addressed.

Stock Hermes drops every group message the bot isn't addressed in, so when
someone does address it, it has no idea what the group was talking about.
Telegram has an "observe" mode for this; WhatsApp doesn't. This adds it:

- observe(): a message in an allowed group that doesn't address the bot is
  stored in the group's session as an ``observed`` row, and nothing is sent.
- attribute(): a message that does address the bot gets the sender's name,
  and a channel prompt that tells the gateway to hand the observed rows to
  the model as context, not as requests to answer one by one.

Which groups: whatsapp.group_policy "allowlist" + whatsapp.group_allow_from
in config.yaml. One session per group needs group_sessions_per_user: false.
"""
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)

# gateway/run.py separates observed rows only when this marker is in the
# channel prompt (patched there to accept it next to Telegram's).
MARKER = "observed WhatsApp group context"

GROUP_PROMPT = (
    "You are in a WhatsApp group chat. Each message starts with [sender name].\n"
    f"- {MARKER} may be given in a separate context-only block before the "
    "current message: it is the group's conversation, not necessarily addressed to you.\n"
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


def is_followed_group(adapter, data):
    if not data.get("isGroup") or data.get("fromMe"):
        return False
    return adapter._is_group_allowed(str(data.get("chatId") or ""))


def observe(adapter, data):
    """Store an unaddressed group message as context. Never raises."""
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
        entry = store.get_or_create_session(source)
        row = {
            "role": "user",
            "content": f"[{_who(data)}]\n{text}",
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            "observed": True,
        }
        if data.get("messageId"):
            row["message_id"] = str(data["messageId"])
        store.append_to_transcript(entry.session_id, row)
    except Exception as exc:
        logger.warning("[whatsapp] could not observe group message: %s", exc)


def attribute(data, body):
    """(body, channel_prompt) for a message that reached the bot."""
    if not data.get("isGroup") or body.startswith("/"):
        return body, None
    return f"[{_who(data)}]\n{body}", GROUP_PROMPT
