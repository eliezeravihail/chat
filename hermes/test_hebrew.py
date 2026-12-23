"""Self-test of aharon_hebrew.py (no network, a temporary home). Run by patch-hermes.sh."""
import asyncio
import os
import pathlib
import sqlite3
import sys
import tempfile

home = pathlib.Path(tempfile.mkdtemp())
os.environ["HERMES_HOME"] = str(home)
(home / "souls").mkdir()
if len(sys.argv) > 1:                # the patched copy, before it is installed
    sys.path.insert(0, sys.argv[1])
from gateway import aharon_compare as C, aharon_hebrew as H, aharon_souls as S

K, MODEL = "agent:main:whatsapp:dm:x", "mistralai/mistral-5-flash"
EN = "I hear you, דוד. That sounds like a really painful evening, and I will not continue this conversation."
HE = "זה באמת היה ערב קשה. מה הכי כאב לך בו?"
MIXED = HE + " I am staying right here with you in this moment."

# what counts as a foreign reply
for text in (EN, "Я слышу тебя, это был очень тяжёлый вечер", "我听到你了，今天晚上真的很难过，我会一直在这里陪着你，慢慢说，不着急", MIXED):
    assert H.foreign(text), text
for text in (HE, "", "1201", "OK 👍", "יש לזה שם: Obsessive Compulsive Disorder, או OCD.", "ROCD",
             "אפשר לקרוא כאן: https://www.example.org/a-very-long-address/that-goes-on-and-on",
             "I hear you, דוד. זה באמת היה ערב קשה."):
    assert not H.foreign(text), text


def said(*texts):
    return [{"role": "user", "content": t} for t in texts]


# who expects Hebrew
for texts, want in {("היה לי ערב קשה",): True, ("יש לי OCD",): True, ("היה לי קשה", "👍"): True,
                    ("[David] היה קשה",): True, ("I had a hard evening",): False, ("שלום", "how are you"): False,
                    ("תכתוב לי את זה באנגלית",): False, ("תתרגם לי", "כן"): False, (): False}.items():
    assert H.expects_hebrew(said(*texts)) == want, texts

db = sqlite3.connect(home / "state.db")
db.execute("create table sessions(id text, system_prompt text)")
db.execute("create table messages(id integer primary key, session_id text, role text, content text, "
           "api_content text, reasoning text, reasoning_content text, reasoning_details text)")
db.execute("insert into sessions values('s', ?)", ("SOUL\nModel: " + C.OWN,))
db.commit()
asked = []


class Runner:
    _agent_cache, evicted = {}, 0

    def _evict_cached_agent(self, key):
        self.evicted += 1


def turn(own, answers, text="היה לי ערב קשה", key=K, **kw):
    """(what is sent, what is saved, the result) for one reply; answers: of the repeated requests."""
    left = list(answers)
    asked.clear()
    C._dirty.clear()

    def ask(messages, model, timeout):
        asked.append((messages, model))
        a = left.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    C._ask = ask
    db.execute("insert into messages(session_id, role, content) values('s','assistant',?)", (own,))
    db.commit()
    res = {"model": MODEL, "messages": said(text) + [{"role": "assistant", "content": own}], **kw}
    out = asyncio.run(H.after_reply(Runner(), key, "s", res, own))
    return out, db.execute("select content from messages order by id desc").fetchone()[0], res


# a Hebrew reply, or one that was asked for in English: nothing happens
assert turn(HE, [])[:2] == (HE, HE) and not asked and not C._dirty
assert turn(EN, [], text="איך אומרים את זה באנגלית?")[:2] == (EN, EN) and not asked
assert turn(EN, [], text="I had a hard evening")[0] == EN and not asked
assert turn(EN, [], failed=True)[0] == EN and turn(EN, [], already_sent=True)[0] == EN and not asked

# a foreign reply is replaced where it is sent, saved and passed on; the cached agent is dropped
out, saved, res = turn(EN, [HE, HE])
assert out == saved == res["messages"][-1]["content"] == HE and K in C._dirty
request, model = asked[0]
assert model == MODEL and request[0]["content"] == "SOUL\nModel: " + C.OWN + H.NOTE   # its own model, unswapped
assert request[1:] == said("היה לי ערב קשה")                                         # without the foreign reply
r = Runner()


class Ev:
    text, raw_message, source = "המשך", {"body": "המשך"}, None


asyncio.run(C.on_message(r, Ev, K))
assert r.evicted == 1 and K not in C._dirty

# one of the two is foreign, empty or fails: the other is used
for bad in (EN, "", OSError()):
    assert turn(EN, [bad, HE])[:2] == (HE, HE), bad

# neither is Hebrew: a fixed message, with the help lines when there is a hint of danger
for bad in ([EN, EN], [OSError(), OSError()]):
    assert turn(EN, bad)[:2] == (H.SORRY, H.SORRY)
assert "1201" in turn(EN, [EN, EN], text="בא לי לא להתעורר")[0]
assert "1201" in turn("If you are thinking about suicide, please talk to someone close", [EN, EN])[0]
assert turn(MIXED, [EN, EN])[0] == MIXED           # mostly Hebrew: still the best there is

# Torani, and an error text that is not the model's reply, are left alone
real, S.choice = S.choice, lambda key: "torani"
assert turn(EN, [])[0] == EN and not asked
S.choice = real
res = {"model": MODEL, "messages": said("היה קשה") + [{"role": "assistant", "content": HE}]}
assert asyncio.run(H.after_reply(Runner(), K, "s", res, EN)) == EN and not asked

# in a comparison, a foreign challenger is not offered
C.start(K, "owner")
C._ask = lambda messages: EN
res = {"model": C.OWN, "messages": said("היה קשה") + [{"role": "assistant", "content": HE}]}
assert asyncio.run(C.after_reply(Runner(), None, K, "s", res, HE)) == HE
print("    Hebrew reply self-test ok")
