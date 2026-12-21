"""Torani's study tracker: where a study stands, and what to do there.

A study has four stages: collect (no study yet), sources (one source at a
time, the learner asks), answers, sheet. The state of each chat is a JSON file
in ~/.hermes/torani-study/, written by the torani_study tool. On every turn
context() puts the state and the rules of the current stage, and only of that
stage, before the learner's message (gateway/run.py, patched by
patch-hermes.sh). The rules are the Hebrew files in ~/.hermes/souls/torani-skills/
(repo: torani-skills/).

/new, and every other reset of the chat, calls clear(): the state moves to
<key>.prev.json, so the last study can be recovered by hand.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor

SKILLS = {"collect": "1-sources.md", "sources": "2-questions.md",
          "answers": "3-answers.md", "sheet": "4-summary.md"}
STAGE_NAMES = {"collect": "איסוף מקורות", "sources": "שאלות על המקורות",
               "answers": "תשובות", "sheet": "סיכום ודף לימוד"}
MAX_SOURCES = 20
MAX_EXCERPT = 600
_lock = threading.RLock()


# --- state ------------------------------------------------------------------
def _home():
    return pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")


def is_torani(session_key):
    k = str(session_key or "")
    return ":group:" in k and k.endswith(":torani")


def _path(session_key):
    return _home() / "torani-study" / (re.sub(r"[^A-Za-z0-9.-]+", "_", str(session_key)) + ".json")


def load(session_key):
    try:
        return json.loads(_path(session_key).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _save(session_key, st):
    p = _path(session_key)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, p)


def clear(session_key):
    """A new conversation: the chat's study ends."""
    if not is_torani(session_key):
        return
    with _lock:
        p = _path(session_key)
        if p.exists():
            os.replace(p, p.with_suffix(".prev.json"))


# --- what Torani sees ---------------------------------------------------------
def skill(stage):
    try:
        return (_home() / "souls" / "torani-skills" / SKILLS[stage]).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _where(st):
    asked = sum(1 for q in st["questions"] if q["approved"])
    return (f"שלב: {STAGE_NAMES[st['stage']]} | מקור {st['index']} מתוך {len(st['sources'])} | "
            f"שאלות שמורות: {asked}")


def _open_questions(st):
    done = {i for a in st["answers"] if a["agreed"] for i in a["questions"]}
    return [q["id"] for q in st["questions"] if q["approved"] and q["id"] not in done]


def _overview(st):
    lines = [f"נושא: {st['topic']}", _where(st)]
    src = st["sources"][st["index"] - 1]
    lines.append(f"המקור הנוכחי: {src['he_ref']}: {src['text']}")
    if st["stage"] != "sources":
        lines += ["המקורות:"] + [f"{i}. {s['he_ref']}: {s['text'][:200]}" for i, s in enumerate(st["sources"], 1)]
    if st["questions"]:
        lines.append("השאלות:")
        lines += [f"שאלה {q['id']} (מקור {q['source']}{'' if q['approved'] else ', ממתינה לאישור הלומד'}): {q['text']}"
                  for q in st["questions"]]
    if st["answers"]:
        lines.append("התשובות:")
        lines += [f"תשובה {a['id']} (לשאלות {', '.join(map(str, a['questions'])) or 'ללא'}; "
                  f"{'הציע הלומד' if a['by'] == 'learner' else 'הצעת תורני'}; "
                  f"{'הוסכמה' if a['agreed'] else 'עוד לא הוסכמה'}): {a['text']}" for a in st["answers"]]
    if st["stage"] != "sources" and _open_questions(st):
        lines.append("שאלות פתוחות: " + ", ".join(map(str, _open_questions(st))))
    return "\n".join(lines)


def context(session_key):
    """The block before the learner's message, or None when it isn't Torani's chat."""
    if not is_torani(session_key):
        return None
    st = load(session_key)
    stage = st["stage"] if st else "collect"
    return ("[מצב הלימוד - לעיניך בלבד]\n" + (_overview(st) if st else "עוד לא נפתח לימוד.")
            + "\n\n" + skill(stage)).strip()


def wrap(session_key, message):
    """The message for the model with context() before it; others' are unchanged."""
    block = context(session_key)
    if not block:
        return message
    with _lock:
        st = load(session_key)
        if st:                               # a new message: see _approve()
            st["turn"] = st.get("turn", 0) + 1
            _save(session_key, st)
    prefix = block + "\n\n[הודעת הלומד]\n"
    if isinstance(message, str):
        return prefix + message
    if isinstance(message, list):
        return [{"type": "text", "text": prefix}] + message
    return message


def clean_reply(text):
    """The reply without status lines that the model copied from the tool."""
    lines = [l for l in str(text).split("\n")
             if l.strip() not in ("[לעיניך בלבד]", "[מצב הלימוד - לעיניך בלבד]", "הצג ללומד:")
             and not l.startswith("# שלב ")
             and not re.match(r"\W*שלב:.*\|.*מקור \d+ מתוך \d+", l)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() or text


def search_gate(session_key, learner_asked):
    """While questions are collected, a search needs the learner's own request."""
    if learner_asked is True or not is_torani(session_key):
        return None
    st = load(session_key)
    if not st or st["stage"] != "sources":
        return None
    return ("לא בוצע חיפוש: אתם בשלב השאלות. אם הלומד שאל שאלה על המקור, רשום אותה עם torani_study "
            "action=add_question ואל תענה עליה. רק אם הלומד ביקש במפורש תשובה או חיפוש, קרא שוב עם learner_asked=true.")


# --- actions ------------------------------------------------------------------
class Refused(Exception):
    """A request that can't be done; the text goes back to the model."""


def _show(st, intro=""):
    s = st["sources"][st["index"] - 1]
    return f"הצג ללומד:\n{intro}*מקור {st['index']} מתוך {len(st['sources'])}*\n{s['he_ref']}\n{s['text']}"


def _bare(s):
    """Letters only: no vowel points, cantillation or punctuation."""
    s = re.sub(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]", "", str(s or ""))
    return " ".join(re.sub(r"[^\w]+", " ", s.replace("\u05BE", " ")).split())


def _check_source(item, fetch):
    """The source as it will be shown, or None. A quote is kept only if it is
    really in Sefaria's text; otherwise the text itself is used, shortened."""
    ref = str(item.get("ref") or "").strip()
    if not ref:
        return None
    try:
        he_ref, real, lines = fetch(ref)
    except Exception:
        return None
    full = " ".join(re.sub(r"^\d+(:\d+)*\) ", "", l) for l in lines).strip()
    if not full:
        return None
    quote = str(item.get("text_excerpt") or "").strip()
    parts = [p for p in (_bare(p) for p in re.split(r"\[?(?:…|\.\.\.)\]?", quote)) if p]
    whole = f" {_bare(full)} "
    at = 0                          # the parts must follow each other as in the source
    for p in parts:
        at = whole.find(f" {p} ", at)
        if at < 0:
            break
        at += len(p) + 1
    exact = bool(parts) and at >= 0
    text = quote if exact else full
    if len(text) > MAX_EXCERPT:
        text = text[:MAX_EXCERPT].rsplit(" ", 1)[0] + "…"
    return {"ref": real, "he_ref": he_ref, "heading": item.get("heading") or None, "text": text,
            "partial": _bare(text) != _bare(full), "replaced": bool(quote) and not exact}


def _source_list(value):
    """The sources argument as a list of dicts. Some models send the list as a
    JSON string, often broken by a Hebrew abbreviation's quote mark (ת"ר)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = [{"ref": ref, "text_excerpt": quote} for ref, quote in re.findall(
                r'"ref"\s*:\s*"([^"]+)"(?:[^{}]*?"text_excerpt"\s*:\s*"(.*?)"\s*[,}])?', value, re.S)]
    if isinstance(value, dict):
        value = [value]
    return [s if isinstance(s, dict) else {"ref": s} for s in value or []]


def _start(key, args, fetch):
    old = load(key)
    if old and (old["questions"] or old["answers"]):
        raise Refused("כבר פתוח כאן לימוד עם שאלות שמורות. לנושא חדש הצע ללומד לשלוח /new.")
    items = _source_list(args.get("sources"))[:MAX_SOURCES]
    topic = str(args.get("topic") or "").strip()
    if not topic or not items:
        raise Refused("לפתיחת לימוד צריך topic ו-sources.")
    with ThreadPoolExecutor(6) as ex:
        checked = list(ex.map(lambda s: _check_source(s, fetch), items))
    sources = [s for s in checked if s]
    if not sources:
        raise Refused("אף מקור לא נמצא בספריא. בדוק את ה-ref של כל מקור ב-sefaria_text ונסה שוב.")
    notes = []
    lost = [str(i.get("ref")) for i, s in zip(items, checked) if not s]
    if lost:
        notes.append("מקורות שלא נמצאו בספריא ולא נכנסו: " + "; ".join(lost))
    swapped = [s["he_ref"] for s in sources if s.pop("replaced")]
    if swapped:
        notes.append("הקטע שנתת לא תאם את הטקסט בספריא, והוחלף בטקסט המקורי: " + "; ".join(swapped))
    st = {"topic": topic, "stage": "sources", "index": 1, "sources": sources, "questions": [], "answers": []}
    intro = (f"אספתי {len(sources)} מקורות. אביא אותם אחד אחד. על כל מקור אפשר לשאול, "
             "ואני אשמור את השאלות. כדי להתקדם כתבו: הבא.\n\n")
    return st, "\n".join(["הלימוד נפתח."] + notes + [_show(st, intro)])


def _int(value, what):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise Refused(f"חסר מספר תקין: {what}.")


def _find(items, n, what):
    for x in items:
        if x["id"] == n:
            return x
    raise Refused(f"אין {what} {n}.")


def _flag(value):
    return value is True or str(value).strip().lower() == "true"


def _goto(st, n):
    if not 1 <= n <= len(st["sources"]):
        raise Refused(f"אין מקור {n}. יש {len(st['sources'])} מקורות.")
    st["index"], st["stage"] = n, "sources"
    return _show(st)


def _next(st):
    if st["index"] >= len(st["sources"]):
        return "זה היה המקור האחרון. הצג את השאלות שנאספו, והצע ללומד לעבור לתשובות."
    return _goto(st, st["index"] + 1)


def _add_question(st, args):
    text = str(args.get("text") or "").strip()
    if not text:
        raise Refused("חסר text: נוסח השאלה.")
    by = "torani" if args.get("by") == "torani" else "learner"
    n = _int(args.get("source_n") or st["index"], "source_n")
    if not 1 <= n <= len(st["sources"]):
        raise Refused(f"אין מקור {n}.")
    q = next((q for q in st["questions"] if q["source"] == n and _bare(q["text"]) == _bare(text)), None)
    if q is None:
        q = {"id": len(st["questions"]) + 1, "text": text, "source": n, "by": by, "approved": False,
             "turn": st.get("turn", 0)}
        st["questions"].append(q)
    q["approved"] = q["approved"] or by == "learner"   # Torani's own wait for approve_question
    if not q["approved"]:
        return f"שאלה {q['id']} ממתינה לאישור. הצג ללומד את נוסח השאלה. כשיאשר: action=approve_question עם id={q['id']}."
    return f"כתוב ללומד רק: שאלה {q['id']} נשמרה."


def _approve(st, args):
    q = _find(st["questions"], _int(args.get("id"), "id"), "שאלה")
    if not q["approved"] and q["turn"] == st.get("turn", 0):     # only the learner approves
        raise Refused("הלומד עוד לא ראה את השאלה. הצג לו עכשיו את נוסח השאלות שהצעת, וחכה לתשובתו.")
    q["approved"] = True
    return f"כתוב ללומד: שאלה {q['id']} נשמרה."


def _add_answer(st, args):
    text = str(args.get("text") or "").strip()
    if not text:
        raise Refused("חסר text: נוסח התשובה.")
    ids = args.get("question_ids")
    ids = ids if isinstance(ids, list) else [] if ids in (None, "") else [ids]
    ids = sorted({_int(i, "question_ids") for i in ids})
    for i in ids:
        _find(st["questions"], i, "שאלה")
    a = {"id": len(st["answers"]) + 1, "text": text, "questions": ids,
         "by": "learner" if args.get("by") == "learner" else "torani", "agreed": _flag(args.get("agreed"))}
    st["answers"].append(a)
    return f"תשובה {a['id']} נרשמה" + (" כתשובה מוסכמת." if a["agreed"] else " כהצעה.")


def _agree(st, args):
    a = _find(st["answers"], _int(args.get("id"), "id"), "תשובה")
    a["agreed"] = True
    return f"תשובה {a['id']} סומנה כמוסכמת."


def _set_stage(st, args):
    stage = args.get("stage")
    if stage not in ("sources", "answers", "sheet"):
        raise Refused("stage צריך להיות sources, answers או sheet.")
    st["stage"] = stage
    return _show(st) if stage == "sources" else _overview(st)


def _sheet(st, args, render):
    summary = str(args.get("summary") or "").strip()
    if not summary:
        raise Refused("חסר summary. נסח סיכום, הצג אותו ללומד לאישור, ואז קרא שוב.")
    rows, number = [], {}
    for n, s in enumerate(st["sources"], 1):
        qs = [q for q in st["questions"] if q["approved"] and q["source"] == n]
        for q in qs:                         # the sheet numbers questions by source
            number[q["id"]] = len(number) + 1
        rows.append((s["heading"], s["he_ref"], s["ref"], [s["text"]],
                     "[קטע מתוך המקור. המקור המלא בקישור]" if s["partial"] else None, [q["text"] for q in qs]))
    replies = [(a["text"] if a["agreed"] else "הצעה שעוד לא הוסכמה: " + a["text"],
                sorted(number[i] for i in a["questions"] if i in number)) for a in st["answers"]]
    st["stage"] = "sheet"
    return render(st["topic"], rows, replies, summary)


_SIMPLE = {"add_question": _add_question, "approve_question": _approve, "add_answer": _add_answer,
           "agree_answer": _agree, "set_stage": _set_stage}
ACTIONS = ["start", "next_source", "goto_source", "status", "make_sheet", *_SIMPLE]


def run(session_key, args, fetch, render):
    """One torani_study call. fetch(ref) -> (he_ref, ref, lines); render builds the PDF."""
    if not is_torani(session_key):
        return "הכלי פועל רק בקבוצה של תורני."
    action = str(args.get("action") or "").strip()
    with _lock:
        try:
            if action == "start":
                st, msg = _start(session_key, args, fetch)
            else:
                st = load(session_key)
                if st is None:
                    raise Refused("עוד לא נפתח לימוד. אסוף מקורות ואז action=start.")
                if action == "status":
                    msg = _overview(st)
                elif action == "next_source":
                    msg = _next(st)
                elif action == "goto_source":
                    msg = _goto(st, _int(args.get("source_n"), "source_n"))
                elif action == "make_sheet":
                    msg = _sheet(st, args, render)
                elif action in _SIMPLE:
                    msg = _SIMPLE[action](st, args)
                else:
                    raise Refused("action לא מוכר: " + action)
            _save(session_key, st)
        except Refused as exc:
            st, msg = load(session_key), f"לא בוצע: {exc}"
    stage = st["stage"] if st else "collect"
    return "\n\n".join(x for x in (msg, "[לעיניך בלבד]\n" + (_where(st) + "\n\n" if st else "") + skill(stage)) if x)


SCHEMA = {
    "name": "torani_study",
    "description": (
        "זוכר את מהלך הלימוד בקבוצה: השלב, המקור הנוכחי, השאלות והתשובות. "
        "start פותח לימוד (topic, sources). next_source ו-goto_source עוברים בין המקורות. "
        "add_question שומר שאלה של הלומד על המקור הנוכחי: כל שאלה שלו על החומר נרשמת כך ולא נענית. "
        "approve_question מאשר שאלה שהצעת. add_answer רושם תשובה, agree_answer מסמן שהוסכמה. "
        "set_stage עובר שלב כשהלומד מבקש: 'נעבור לתשובות' הוא answers, 'סיכום' הוא sheet, חזרה למקורות היא sources. "
        "status מציג את הכול. make_sheet בונה דף PDF מהלימוד (summary) ומחזיר שורת MEDIA להעתקה."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ACTIONS},
            "topic": {"type": "string", "description": "start: נושא הלימוד"},
            "sources": {
                "type": "array", "description": "start: המקורות לפי סדר הלימוד",
                "items": {
                    "type": "object",
                    "properties": {
                        "ref": {"type": "string", "description": "ref של ספריא באנגלית"},
                        "heading": {"type": "string", "description": "אופציונלי: כותרת פרק לפני המקור בדף"},
                        "text_excerpt": {"type": "string", "description": "הקטע הממוקד שנוגע לעניין, מועתק מילה במילה מ-sefaria_text"},
                    },
                    "required": ["ref", "text_excerpt"],
                },
            },
            "text": {"type": "string", "description": "add_question, add_answer: נוסח השאלה או התשובה"},
            "source_n": {"type": "integer", "description": "goto_source: מספר המקור. add_question: רק אם השאלה על מקור שאינו הנוכחי"},
            "by": {"type": "string", "enum": ["learner", "torani"], "description": "מי שאל או הציע"},
            "agreed": {"type": "boolean", "description": "add_answer: true רק אם הלומד הסכים לתשובה"},
            "id": {"type": "integer", "description": "approve_question: מספר השאלה. agree_answer: מספר התשובה"},
            "question_ids": {"type": "array", "items": {"type": "integer"}, "description": "add_answer: השאלות שהתשובה עונה עליהן"},
            "stage": {"type": "string", "enum": ["sources", "answers", "sheet"], "description": "set_stage"},
            "summary": {"type": "string", "description": "make_sheet: הסיכום שהלומד אישר"},
        },
        "required": ["action"],
    },
}
