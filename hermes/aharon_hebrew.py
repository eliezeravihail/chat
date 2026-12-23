"""A reply in a foreign language never reaches someone who writes Hebrew.

Mistral, after a long and hard Hebrew message, sometimes answers in English,
and once also refused to go on. For Aharon and Yosef, such a reply is not sent:
the same model is asked again for the same turn, twice at once, and the first
Hebrew answer is sent and saved in place of the foreign one. If neither is in
Hebrew, a short fixed message is sent instead.

Untouched: a person who writes in another language or asks for one, a Hebrew
reply with foreign words in it, and Torani. A refusal in Hebrew is not noticed.

The log records that it happened, never any text.
"""
import asyncio
import logging
import re

from gateway import aharon_compare as C, aharon_souls as S

logger = logging.getLogger(__name__)
HELPERS = ("aharon", "yosef")
TIMEOUT = 45
RUN = 8              # this many foreign words in a row are a foreign sentence
NOTE = "\n\nכתוב את כל התשובה בעברית."            # added to the repeated request only
SORRY = "משהו השתבש לי בתשובה. אפשר לשלוח לי שוב את ההודעה האחרונה?"
HELP = "\n\nאם יש לך מחשבות לפגוע בעצמך, או שיש סכנה, אפשר להתקשר עכשיו לער\"ן 1201 או למד\"א 101."

ASKED = re.compile(r"תרג|אנגלי|צרפתי|רוסי|ספרדי|ערבית|גרמני|english|translat", re.I)
DANGER_EN = re.compile(r"suicid|kill (?:your|my)self|(?:hurt|harm)(?:ing)? (?:your|my)self|end (?:your|my) life", re.I)
NOT_TEXT = re.compile(r"https?://\S+|\S+@\S+|\bMEDIA:\S+")
WORD = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")


def _words(text):
    """[True for a Hebrew word, False for a foreign one], and letters of each kind."""
    words = WORD.findall(NOT_TEXT.sub(" ", text or ""))
    kinds = [bool(re.search("[א-ת]", w)) for w in words]
    hebrew = sum(len(w) for w, k in zip(words, kinds) if k)
    return kinds, hebrew, sum(map(len, words)) - hebrew


def mostly_foreign(text):
    kinds, hebrew, other = _words(text)
    return other > hebrew and other >= 20 and kinds.count(False) > kinds.count(True)


def foreign(text):
    """Mostly not Hebrew, or holding a whole foreign sentence."""
    run = longest = 0
    for is_hebrew in _words(text)[0]:
        run = 0 if is_hebrew else run + 1
        longest = max(longest, run)
    return mostly_foreign(text) or longest >= RUN


def expects_hebrew(messages):
    """The last message with words in it is in Hebrew, and no other language was asked for."""
    said = [m["content"] for m in messages if m.get("role") == "user" and isinstance(m.get("content"), str)]
    if any(ASKED.search(t) for t in said[-2:]):
        return False
    for text in reversed(said[-5:]):
        kinds = _words(re.sub(r"^\s*\[[^\]]*\]", "", text))[0]       # without [sender]
        if kinds:
            return any(kinds)
    return False


async def _again(request, model):
    """The first Hebrew reply of two, or None."""
    calls = [asyncio.create_task(asyncio.to_thread(C._ask, request, model, TIMEOUT)) for _ in range(2)]
    try:
        for done in asyncio.as_completed(calls):
            try:
                reply = await done
            except Exception as e:
                logger.warning("reply language: asking again failed (%s)", type(e).__name__)
                continue
            if reply and not foreign(reply):
                return reply
        return None
    finally:
        for c in calls:
            c.cancel()


async def after_reply(runner, session_key, session_id, result, response):
    """The reply to send: as is, or in Hebrew instead of a foreign one."""
    if (not response or not foreign(response) or result.get("failed") or result.get("already_sent")
            or S.choice(session_key) not in HELPERS):
        return response
    messages = result.get("messages") or []
    at = next((i for i in reversed(range(len(messages))) if messages[i].get("role") == "assistant"), None)
    own = messages[at].get("content") if at is not None else None
    if not isinstance(own, str) or own.strip() != response.strip():
        return response                               # an error text of Hermes, not the model's reply
    if not expects_hebrew(messages):
        return response
    model = result.get("model")
    reply = None
    try:
        system = await asyncio.to_thread(C._system, runner, session_key, session_id)
        if model and system:
            reply = await _again(C._request(system + NOTE, messages, swap=False), model)
    except Exception as e:
        logger.warning("reply language: could not ask again (%s)", type(e).__name__)
    logger.warning("reply language: a foreign reply of %s was %s", model,
                   "replaced" if reply else "stopped" if mostly_foreign(response) else "sent, no better one")
    if not reply:
        if not mostly_foreign(response):
            return response                           # Hebrew with a foreign sentence: better than nothing
        recent = " ".join(str(m.get("content")) for m in messages[-4:])
        reply = SORRY + (HELP if C.DANGER.search(recent) or DANGER_EN.search(recent) else "")
    # The history must hold what was sent, or the model goes on in English.
    try:
        if await asyncio.to_thread(C._replace_reply, session_id, response, reply):
            C._dirty.add(session_key)
        else:
            logger.warning("reply language: the saved reply was not replaced")
    except Exception as e:
        logger.warning("reply language: the saved reply was not replaced (%s)", type(e).__name__)
    result["messages"] = [*messages[:at], {**messages[at], "content": reply}, *messages[at + 1:]]
    return reply
