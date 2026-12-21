"""Tests of the patched Hermes. Usage: python selftest.py <dir of the patched copy>

Run by install_patches.py before anything is installed, and by CI. No network
and no real data: every home directory here is temporary.
"""
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, sys.argv[1])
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
print("    self-test ok")
