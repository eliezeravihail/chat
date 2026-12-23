"""A short blind comparison of two models inside one private chat.

While a comparison is open, each ordinary message gets two numbered replies,
one from the chat's own model and one from the challenger, in random order and
without model names. The person answers 1 or 2. It goes on until 10 pairs were
rated: a pair left without an answer is not counted. Every pair says "N of 10",
so it is clear this is temporary.

- The conversation always goes on from the chat's own model's reply. Picks are
  only counted; nothing changes before the end.
- A message or reply that hints at danger is never turned into a rating: one
  ordinary reply is sent. If only the challenger noticed the danger, its reply
  is the one sent and saved.
- At the end: if every rated pair picked the challenger, the chat moves to it and is
  told so. Otherwise nothing changes. Either way the owner gets the counts.

State: ~/.hermes/souls/compare.json, keyed by a hash of the chat; it holds
order, picks and the owner's chat id, never message text.

Start one (the gateway need not restart):
  python -m gateway.aharon_compare start <session key> <owner chat id>
"""
import asyncio
import json
import logging
import os
import random
import re
import sqlite3
import sys
import time
import urllib.request

from gateway import aharon_souls as S

logger = logging.getLogger(__name__)
ROUNDS = 10          # rated pairs, not sent ones
OWN, OTHER = "deepseek/deepseek-v4.1-flash", "mistralai/mistral-5-flash"
LABELS = {OWN: "DeepSeek", OTHER: "Mistral"}
TIMEOUT = 60

DANGER = re.compile(
    r"1201|ער[\"״”']?ן|מד[\"״”']א|משטרה|לפגוע בעצמ|לפגוע בך|להתאבד|התאבדות|אובדני|פסיכיאטר"
    r"|לא לחיות|לחיות יותר|להתעורר|להיעלם|למות|בלעדיי|אלימות|מכה אותי|דחף אותי|מרביץ")
FIRST = {"1", "אחת", "ראשונה", "הראשונה"}
SECOND = {"2", "שתיים", "שניה", "שנייה", "השניה", "השנייה"}
TIE = {"שתיהן", "שווה", "שוות", "תיקו", "זהות"}
FILLER = set("תשובה התשובה מספר טובה הטובה יותר ביותר הכי עדיפה העדיפה היא זו לדעתי אני "
             "בוחר בוחרת מעדיף מעדיפה את".split())

_dirty = set()   # sessions whose cached agent holds a replaced reply (danger, or aharon_hebrew.py)


# --- state ---------------------------------------------------------------
def _path():
    return S._home() / "souls" / "compare.json"


def _load():
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(d):
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def _open(session_key):
    """(all state, this chat's open comparison or None)"""
    d = _load()
    c = d.get(S._key(session_key)) if session_key else None
    return d, (c if c and not c.get("done") else None)


def _order():
    """Who comes first in the next ten pairs: each model in half of them."""
    own_first = [True, False] * 5
    random.shuffle(own_first)
    return own_first


def _rated(c):
    return sum(p is not None for p in c["picks"])


def start(session_key, report_to):
    """Open a comparison."""
    d = _load()
    d[S._key(session_key)] = {"own_first": _order(), "picks": [], "closed": 0, "skipped": 0,
                              "done": False, "report_to": report_to, "t": int(time.time())}
    _save(d)


# --- the person's answer ---------------------------------------------------
def parse_pick(text):
    """(1, 2, "tie" or None, True when the message holds more than the pick)"""
    t = str(text or "").strip(" \t\r\n\u200e\u200f")
    words = re.findall(r"[^\s.,:;!?()*\-–]+", t)
    hits = [1 if w in FIRST else 2 if w in SECOND else "tie" for w in words
            if w in FIRST or w in SECOND or w in TIE]
    if len(hits) == 1 and all(w in FIRST | SECOND | TIE | FILLER for w in words):
        return hits[0], False
    m = re.match(r"([12])\s*[.,:;)\-–\n]\s*\S", t)
    return (int(m.group(1)), True) if m else (None, False)


def _replace_reply(session_id, old, new):
    """Swap the last saved reply, if it is still the one that was shown."""
    con = sqlite3.connect(S._home() / "state.db", timeout=10)
    try:
        with con:
            row = con.execute("select id, content from messages where session_id=? and role='assistant' "
                              "order by id desc limit 1", (session_id,)).fetchone()
            if not row or (row[1] or "").strip() != old.strip():
                return False
            con.execute("update messages set content=?, api_content=null, reasoning=null, "
                        "reasoning_content=null, reasoning_details=null where id=?", (new, row[0]))
            return True
    finally:
        con.close()


async def on_message(runner, event, session_key, busy=False):
    """Handle an answer to the last pair. Returns the bot's reply, or None to go on."""
    if not busy and session_key in _dirty:
        _dirty.discard(session_key)
        runner._evict_cached_agent(session_key)
    d, c = _open(session_key)
    if not c or len(c["picks"]) == c["closed"]:
        return None                                   # no pair is waiting for an answer
    text = S._body(event)
    pick, more = parse_pick(text)
    if pick is None:
        if not busy and not text.strip().startswith("/"):
            c["closed"] = len(c["picks"])             # moved on without rating
            _save(d)
        return None
    if pick == "tie":
        winner = "tie"
    else:
        winner = OWN if (pick == 1) == c["own_first"][len(c["picks"]) - 1] else OTHER
    c["picks"][-1] = winner
    c["closed"] = len(c["picks"])
    _save(d)
    if _rated(c) >= ROUNDS:
        end = await _finish(runner, event.source, session_key)
        return None if more else "נרשם, תודה.\n\n" + end
    return None if more else "נרשם, תודה."


# --- two replies -------------------------------------------------------------
def _request(system, messages, swap=True):
    """The same conversation for the challenger (swap), ending at the person's message."""
    out = []
    for m in messages:
        role, text = m.get("role"), m.get("api_content") or m.get("content")
        if role not in ("user", "assistant") or not isinstance(text, str) or not text.strip():
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[-1]["role"] == "assistant":
        out.pop()
    return [{"role": "system", "content": system.replace(OWN, OTHER) if swap else system}] + out


def _ask(messages, model=OTHER, timeout=TIMEOUT):
    body = {"model": model, "messages": messages, "max_tokens": 8000}
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
        {"Authorization": f"Bearer {S._env_key('OPENROUTER_API_KEY')}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return (json.load(r)["choices"][0]["message"].get("content") or "").strip()


def _system(runner, session_key, session_id):
    con = sqlite3.connect(f"file:{S._home() / 'state.db'}?mode=ro", uri=True, timeout=10)
    try:
        row = con.execute("select system_prompt from sessions where id=?", (session_id,)).fetchone()
    finally:
        con.close()
    cached = (getattr(runner, "_agent_cache", None) or {}).get(session_key)
    agent = cached[0] if isinstance(cached, tuple) else cached
    extra = getattr(agent, "ephemeral_system_prompt", None)
    return "\n\n".join(x for x in ((row or [""])[0], extra) if x)


def pair_text(n, first, second, intro=False):
    intro = ("ניסוי קצר, ולא לתמיד: עד שיהיו עשר בחירות אשלח לכל הודעה שתי גרסאות, משני מודלים שונים. "
             "אשמח לדעת בכל פעם איזו מהן טובה יותר.\n\n") if intro else ""
    return (f"{intro}*השוואה {n} מתוך {ROUNDS}*\n\n*תשובה 1*\n{first}\n\n*תשובה 2*\n{second}\n\n"
            f"איזו תשובה טובה יותר? אפשר לענות 1 או 2. ההשוואה נמשכת עד {ROUNDS} בחירות.")


async def after_reply(runner, source, session_key, session_id, result, response):
    """The text to send: a numbered pair while a comparison is open, else the reply as is."""
    d, c = _open(session_key)
    if not c or not response:
        return response
    if _rated(c) >= ROUNDS:                           # rated in full, but the end was cut short
        return response + "\n\n" + await _finish(runner, source, session_key)
    if (result.get("failed") or result.get("already_sent") or result.get("model") != OWN
            or S.choice(session_key) != "yosef"):
        return response
    messages = result.get("messages") or []
    own = next((m.get("content") for m in reversed(messages) if m.get("role") == "assistant"), None)
    if not isinstance(own, str) or own.strip() != response.strip():
        logger.warning("comparison: no pair, the reply differs from the saved one")
        return response                               # an error text or an altered reply
    request = _request(await asyncio.to_thread(_system, runner, session_key, session_id), messages)
    try:
        other = await asyncio.to_thread(_ask, request)
    except Exception as e:
        logger.warning("comparison: challenger failed (%s)", type(e).__name__)
        return response
    from gateway import aharon_hebrew
    if not other or aharon_hebrew.foreign(other):
        return response
    recent = " ".join(m["content"] for m in request[1:][-4:])
    if DANGER.search(" ".join((recent, own, other))):
        d, c = _open(session_key)
        c["skipped"] += 1
        _save(d)
        if DANGER.search(other) and not DANGER.search(own):
            if await asyncio.to_thread(_replace_reply, session_id, own, other):
                _dirty.add(session_key)
            return other
        return response
    d, c = _open(session_key)
    if not c:
        return response
    i, n = len(c["picks"]), _rated(c) + 1             # an unrated pair does not use up a number
    if i >= len(c["own_first"]):
        c["own_first"] += _order()
    c["picks"].append(None)
    _save(d)
    first, second = (own, other) if c["own_first"][i] else (other, own)
    return pair_text(n, first, second, intro=i == 0)


# --- the end -------------------------------------------------------------------
async def _finish(runner, source, session_key):
    d, c = _open(session_key)
    picks = c["picks"]
    won = _rated(c) >= ROUNDS and all(p == OTHER for p in picks if p is not None)
    c.update(done=True, moved=won, closed=len(picks))
    _save(d)
    if won:
        S.set_model(session_key, OTHER)
    n = {m: picks.count(m) for m in (OWN, OTHER, "tie", None)}
    counts = f"{LABELS[OTHER]} {n[OTHER]}, {LABELS[OWN]} {n[OWN]}"
    counts += f", תיקו {n['tie']}" if n["tie"] else ""
    counts += f", בלי בחירה {n[None]}" if n[None] else ""
    tail = f"המודל כאן הוחלף ל-{LABELS[OTHER]}." if won else "המודל כאן נשאר כמו שהיה."
    try:
        adapter = runner._adapter_for_source(source)
        await adapter.send(c["report_to"], f"ההשוואה בצ'אט הפרטי הסתיימה.\nהבחירות: {counts}.\n{tail}\n"
                                           f"תשובות שנשלחו בלי השוואה בגלל נושא רגיש: {c['skipped']}.")
    except Exception as e:
        logger.warning("comparison: report not sent (%s)", type(e).__name__)
    return f"ההשוואה הסתיימה, תודה.\nהבחירות: {counts}.\n{tail} אפשר לשנות בכל רגע עם {S.MODEL_COMMAND}."


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "start":
        start(sys.argv[2], sys.argv[3])
        print("started")
    else:
        print({k: {x: v[x] for x in ("picks", "skipped", "done")} for k, v in _load().items()})
