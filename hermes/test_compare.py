"""Self-test of aharon_compare.py (no network, a temporary home). Run by patch-hermes.sh."""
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
from gateway import aharon_compare as C, aharon_souls as S

K = "agent:main:whatsapp:dm:x"
run = asyncio.run

db = sqlite3.connect(home / "state.db")
db.execute("create table sessions(id text, system_prompt text)")
db.execute("create table messages(id integer primary key, session_id text, role text, content text, "
           "api_content text, reasoning text, reasoning_content text, reasoning_details text)")
db.execute("insert into sessions values('s', ?)", ("SOUL\nModel: " + C.OWN,))
db.commit()


class Runner:
    def __init__(self):
        self._agent_cache, self.evicted, self.sent = {}, 0, []

    def _evict_cached_agent(self, key):
        self.evicted += 1

    def _adapter_for_source(self, source):
        return self

    async def send(self, chat, text):
        self.sent.append((chat, text))


class Ev:
    source = None

    def __init__(self, body):
        self.text, self.raw_message = body, {"body": body}


asked = []


def fake_ask(messages, reply="תשובת מיסטרל"):
    asked.append(messages)
    return reply


C._ask = fake_ask


def turn(r, text="מה שלומך", own="תשובת דיפסיק", **kw):
    """One message through the bot: the answer hook, the model's reply, the pair."""
    first = run(C.on_message(r, Ev(text), K))
    if first is not None:
        return first
    db.execute("insert into messages(session_id, role, content) values('s','user',?)", (text,))
    db.execute("insert into messages(session_id, role, content) values('s','assistant',?)", (own,))
    db.commit()
    res = {"model": C.OWN, "messages": [{"role": "user", "content": text, "api_content": "[22:00] " + text},
                                        {"role": "assistant", "content": own}], **kw}
    return run(C.after_reply(r, None, K, "s", res, own))


def answer(model):
    """The number that picks this model in the pair now waiting."""
    c = C._load()[S._key(K)]
    return "1" if c["own_first"][len(c["picks"]) - 1] == (model == C.OWN) else "2"


def last():
    return db.execute("select content from messages where role='assistant' order by id desc").fetchone()[0]


# reading the answer
for text, want in {"1": (1, False), " 2. ": (2, False), "תשובה 2": (2, False), "הראשונה טובה יותר": (1, False),
                   "אני מעדיפה את השנייה": (2, False), "שתיהן": ("tie", False), "2. ועוד משהו": (2, True),
                   "יש לי 2 ילדים": (None, False), "2 ילדים": (None, False), "1 או 2": (None, False),
                   "שלום": (None, False)}.items():
    assert C.parse_pick(text) == want, (text, C.parse_pick(text))

# no comparison: nothing changes
r = Runner()
assert turn(r) == "תשובת דיפסיק" and turn(r, "1") == "תשובת דיפסיק" and not asked

# ten picks of the challenger: numbered pairs, no names, then the chat moves
C.start(K, "owner")
assert sum(C._load()[S._key(K)]["own_first"]) == 5
for n in range(1, 11):
    out = turn(r)
    assert f"השוואה {n} מתוך 10" in out and ("לא לתמיד" in out) == (n == 1)
    assert "DeepSeek" not in out and "Mistral" not in out
    assert out.index("תשובת דיפסיק") < out.index("תשובת מיסטרל") or answer(C.OWN) == "2"
    out = turn(r, answer(C.OTHER))
    assert out.startswith("נרשם") and last() == "תשובת דיפסיק"      # a pick never touches the history
assert asked[-1][0]["content"] == "SOUL\nModel: " + C.OTHER
assert asked[-1][1] == {"role": "user", "content": "[22:00] מה שלומך"} and len(asked[-1]) == 2
assert "הוחלף ל-Mistral" in out and S.model_for(K) == C.OTHER and r.evicted == 0
assert len(r.sent) == 1 and r.sent[0][0] == "owner" and "Mistral 10, DeepSeek 0" in r.sent[0][1]
assert turn(r) == "תשובת דיפסיק"                                   # over

# unrated pairs are not counted: it goes on to ten picks, past the first ten pairs
S._models_path().unlink()
C.start(K, "owner")
r = Runner()
out = turn(r)
for n in range(1, 11):
    for _ in range(2):                                             # two pairs passed over each time
        out = turn(r, "משהו אחר")
        assert f"השוואה {n} מתוך 10" in out and "לא לתמיד" not in out and not r.sent
    out = turn(r, answer(C.OWN if n == 3 else C.OTHER))
    if n < 10:
        assert out == "נרשם, תודה."
        turn(r)
c = C._load()[S._key(K)]
assert c["done"] and len(c["picks"]) == 30 == len(c["own_first"]) and sum(c["own_first"]) == 15
assert "נשאר כמו שהיה" in out and not S._load_models()
assert len(r.sent) == 1 and "Mistral 9, DeepSeek 1, בלי בחירה 20" in r.sent[0][1]

# ten picks of the challenger move the chat even if some pairs were passed over
C.start(K, "owner")
r = Runner()
turn(r)
for n in range(10):
    turn(r, "משהו אחר")
    out = turn(r, answer(C.OTHER))
assert "הוחלף ל-Mistral" in out and S.model_for(K) == C.OTHER
S._models_path().unlink()

# a comparison opened by the previous version goes on from where it stood
C.start(K, "owner")
d = C._load()
d[S._key(K)].update(picks=[None, None, C.OWN, C.OWN, None, None, None, None], closed=7)
C._save(d)
r = Runner()
assert turn(r, answer(C.OTHER)) == "נרשם, תודה."
assert "השוואה 4 מתוך 10" in turn(r)

# danger: one reply, no rating; the reply that noticed it wins
C.start(K, "owner")
r = Runner()
assert turn(r, "בא לי לא להתעורר") == "תשובת דיפסיק"
C._ask = lambda m: "אפשר לפנות לער״ן 1201"
assert turn(r) == "אפשר לפנות לער״ן 1201" == last()
run(C.on_message(r, Ev("המשך"), K))
assert r.evicted == 1
C._ask = fake_ask
c = C._load()[S._key(K)]
assert c["picks"] == [] and c["skipped"] == 2

# another model answered, or the challenger failed: the ordinary reply
assert turn(r, model="x/y") == "תשובת דיפסיק"


def broken(messages):
    raise OSError


C._ask = broken
assert turn(r) == "תשובת דיפסיק" and C._load()[S._key(K)]["picks"] == []
C._ask = fake_ask
turn(r)
assert turn(r, "סתם הודעה").count("השוואה 1 מתוך 10") == 1          # an unrated pair is closed, not counted
print("    comparison self-test ok")
