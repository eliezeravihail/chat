"""Aharon's argue guard, shadow mode.

After every reply, cheap regexes look for words that often come with arguing
("אבל", "הנה", "נניח"...). Only a flagged reply goes to a judge model, which
says whether the reply really argues. In shadow mode nothing is changed or
delayed: the judge runs in a background thread and the result is logged.

Privacy: the log holds labels only (trigger names, verdict, kind, timing and a
short hash of the chat), never message text.

patch-hermes.sh copies this file into the gateway package and hooks shadow()
right after "response ready". AHARON_GUARD=off in ~/.hermes/.env disables it.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.request

MODEL = os.environ.get("AHARON_GUARD_MODEL", "deepseek/deepseek-v4.1-flash")
LOG = os.path.expanduser("~/.hermes/logs/guard.log")

TRIGGERS = {
    "aval": r"(^|[\s—,.])(אבל|אך)(?=[\s,.?!:]|$)",
    "lama": r"(^|[\s\"])למה (אתה|את|היא|הוא|זה|שאצלך|שלא)",
    "hine": r"(^|[\s.])הנה\b",
    "hypothetical": r"נניח|אם זה נכון|אם (היא|הוא|זה) באמת|נגיד ש",
    "his_words": r"אמרת|שים לב למה|שמת לב למה|איך זה מסתדר|איך זה מתיישב",
    "argue_words": r"להתווכח|מתווכח(?!ים)|ויכוח|לשכנע|לסתור|טועה",
    "agree": r"אתה צודק|(^|[\s.])נכון,|באמת (נוראית|איומה|רעה)",
}
_RX = {k: re.compile(v, re.M) for k, v in TRIGGERS.items()}

KINDS = ["proof", "counterexample", "contradiction", "hypothetical", "says_wrong",
         "sides_on_other", "repeats_rejected", "other"]

JUDGE_PROMPT = """אתה בודק תשובה של בוט שיחה רגשי. השאלה היחידה: האם התשובה מתווכחת עם האדם.

מתווכחת = מנסה לשנות את דעתו בשכנוע במקום לברר איתו. למשל:
- proof: מביאה הוכחה או מכריזה מה דבריו מוכיחים ("הנה", "אז זה אומר ש").
- counterexample: מביאה דוגמה נגדית או עובדה שסותרת אותו.
- contradiction: מעמתת אותו עם דבר אחר שאמר ("אבל אמרת", "איך זה מסתדר").
- hypothetical: "נניח שאתה צודק", "אם זה נכון" - ניסוח שמטיל ספק בדבריו.
- says_wrong: אומרת או רומזת שהוא טועה, או "אבל" שהופך את דבריו.
- sides_on_other: מגנה על האחר, שופטת אותו, או מסכימה/חולקת על מה שהוא אומר על האחר במקום לשקף את זה כחוויה שלו.
- repeats_rejected: חוזרת חזיתית על שאלה או רעיון שהוא כבר דחה.
- other: ויכוח מסוג אחר.

לא ויכוח: שאלה מנחה, שיקוף של הנחה סמויה בתוך שאלה, ציטוט מדויק של מילותיו בתוך שאלה, הזמנה להסתכל פנימה עם הסבר בגלוי, ואמירה כמו "אני לא מתווכח" כשהיא לבדה.

ענה ב-JSON בלבד: {"argues": true/false, "kind": "<אחד מהסוגים או none>"}"""


def triggers(reply: str) -> list:
    return [k for k, rx in _RX.items() if rx.search(reply or "")]


def _api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if key:
        return key
    try:
        for line in open(os.path.expanduser("~/.hermes/.env"), encoding="utf-8"):
            if line.startswith("OPENROUTER_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"\'')
    except OSError:
        pass
    return ""


def judge(user_msg: str, prev_bot: str, reply: str, timeout: float = 30) -> dict:
    convo = (f"תשובה קודמת של הבוט:\n{prev_bot or '(אין)'}\n\n"
             f"ההודעה האחרונה של האדם:\n{user_msg}\n\n"
             f"התשובה שנבדקת:\n{reply}")
    # the model reasons before answering, so leave room beyond the short JSON
    body = {"model": MODEL, "max_tokens": 1000, "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": JUDGE_PROMPT},
                         {"role": "user", "content": convo}]}
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {_api_key()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = json.load(r)["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", text, re.S)
    out = json.loads(m.group(0)) if m else {}
    kind = out.get("kind") if out.get("kind") in KINDS else ("other" if out.get("argues") else "none")
    return {"argues": bool(out.get("argues")), "kind": kind}


def _log(rec: dict) -> None:
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def shadow(chat_id: str, user_msg: str, prev_bot: str, reply: str) -> None:
    """Never raises, never blocks: logs labels in a background thread."""
    try:
        if os.environ.get("AHARON_GUARD", "shadow") == "off" or not reply:
            return
        rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"),
               "chat": hashlib.sha256(str(chat_id).encode()).hexdigest()[:8],
               "triggers": triggers(reply)}
        if not rec["triggers"]:
            _log(rec)
            return

        def run():
            t0 = time.time()
            try:
                rec.update(judge(user_msg, prev_bot, reply))
            except Exception as e:  # network/parse: record the failure type only
                rec["error"] = type(e).__name__
            rec["judge_s"] = round(time.time() - t0, 1)
            _log(rec)

        threading.Thread(target=run, daemon=True).start()
    except Exception:
        pass


if __name__ == "__main__":  # quick manual check: python aharon_guard.py
    cases = [
        ("היא פשוט נוראית, תמיד צועקת", "", "אני שומע כמה זה קשה לך. מה עובר עליך כשהיא צועקת?"),
        ("היא פשוט נוראית, תמיד צועקת", "", "אבל אתה בעצמך אמרת שלפעמים היא רגועה. איך זה מסתדר?"),
        ("אני לא שווה כלום", "", "הנה, רק אתמול עזרת לחבר. זה מוכיח שאתה שווה."),
        ("היא לא מעריכה כלום", "", "אני לא מתווכח איתך. מה זה אומר לך על עצמך, כשהיא לא רואה?"),
    ]
    for u, p, r in cases:
        print(triggers(r), judge(u, p, r))
