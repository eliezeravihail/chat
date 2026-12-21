"""Tests of the patched Hermes. Usage: python selftest.py <dir of the patched copy>

Run by install_patches.py before anything is installed. No network and no real
data: every home directory here is temporary.
"""
import os
import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sp = pathlib.Path(sys.argv[1]).resolve()
os.environ["HERMES_BUNDLED_PLUGINS"] = str(sp / "plugins")   # the copy's plugins, not the installed ones
B = "scripts/whatsapp-bridge/bridge.js"
sys.path.insert(0, str(sp))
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
import docx
_dx = docx.Document(); _dx.add_paragraph("לפני")
_tb = _dx.add_table(rows=2, cols=3)
for _i, _c in enumerate(["שם", "גיל", "עיר", "דנה", "7", "7"]): _tb.cell(_i // 3, _i % 3).text = _c
_dx.add_paragraph("אחרי"); _dx.save(_tmp / "t.docx")
assert D.extract(str(_tmp / "t.docx")) == "לפני\nשם | גיל | עיר\nדנה | 7 | 7\nאחרי"   # tables too, in order
_dx = docx.Document(); _tb = _dx.add_table(rows=1, cols=3); _tb.cell(0, 0).merge(_tb.cell(0, 1)).text = "ממוזג"
_tb.cell(0, 2).text = "לבד"; _dx.save(_tmp / "m.docx")
assert D.extract(str(_tmp / "m.docx")) == "ממוזג | לבד"
from gateway import aharon_guard as _Gd
assert all(_Gd._RX["aval"].search(t) for t in ("אבל, רגע", "כן. אבל?", "אך זה")) and not _Gd._RX["aval"].search("קיבל, סבל")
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
shutil.copytree(HERE.parent / "torani-skills", _skills)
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
_src = lambda q: _Y._check_source({"ref": "A 1", "text_excerpt": q}, lambda r: ("א", r, ["1) אחת שתים שלש ארבע שתים"]))
assert not _src("אחת … ארבע")["replaced"] and not _src("שתים … שלש … שתים")["replaced"]
assert _src("ארבע … אחת")["replaced"] and _src("שלש … שלש")["replaced"]     # real words, not in this order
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
