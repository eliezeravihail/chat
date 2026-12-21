"""Sefaria tools for the Torani helper (copied into hermes' plugins/ by patch-hermes.sh).

Tools on Sefaria's public API, no key needed:
- sefaria_search: full-text search in the whole library
- sefaria_text: the exact text of a source by its ref, with a link
- sefaria_links: the sources linked to a ref (commentaries, midrash, halakha...)
- sefaria_pdf: a source sheet as a Hebrew PDF, sent to the chat as a file
and torani_study (study.py), which remembers where the chat's study stands.

The PDF uses the David Libre font (OFL), which patch-hermes.sh downloads
into fonts/ next to this file. Sheets are written to ~/.hermes/torani-sheets/.

The toolset is "sefaria". Only Torani gets it: aharon_souls.toolsets_for()
adds it for Torani's sessions and removes it for every other helper.
"""
from __future__ import annotations

import html
import json
import os
import pathlib
import re
import time
import urllib.parse
import urllib.request

from . import study

SEFARIA = "https://www.sefaria.org"
MAX_CHARS = 12000
FONTS = pathlib.Path(__file__).with_name("fonts")
MAX_QUOTE = 1200   # characters of each source in the PDF; the rest is in the link
TIMEOUT = 25


def _clip(s, n=MAX_CHARS):
    return s if len(s) <= n else s[:n] + "\n…[קוצר]"


def _strip_html(s):
    return re.sub("[\u00a0\u2009]", " ", html.unescape(re.sub(r"<[^>]+>", "", str(s or "")))).strip()


def _flatten(text, prefix=""):
    """Sefaria's nested text arrays -> numbered lines."""
    if isinstance(text, str):
        return [f"{prefix}{_strip_html(text)}"] if text else []
    if isinstance(text, list):
        out = []
        for i, t in enumerate(text, 1):
            out += _flatten(t, f"{prefix}{i}:" if isinstance(t, list) else f"{prefix}{i}) ")
        return out
    return []


def _get_json(url, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "torani-helper/1.0",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def _link(ref):
    return f"{SEFARIA}/{urllib.parse.quote(str(ref).replace(' ', '_'))}"


def search(query, category=None, size=20):
    size = max(1, min(int(size or 20), 25))
    body = {
        "query": query, "type": "text", "field": "naive_lemmatizer", "size": size,
        "slop": 10 if " " in query.strip() else 0, "source_proj": True,
        "sort_method": "score", "sort_fields": ["pagesheetrank"],
    }
    url = f"{SEFARIA}/api/search-wrapper"
    data = None
    if category:
        try:
            data = _get_json(url, {**body, "filters": [category], "filter_fields": ["path"]})
        except Exception:
            data = None
    if data is None:
        data = _get_json(url, body)
    hits = ((data or {}).get("hits") or {}).get("hits") or []
    if not hits:
        return "לא נמצאו תוצאות. נסה ניסוח אחר, מילה בודדת או שורש."
    lines = []
    for h in hits:
        src = h.get("_source") or {}
        hl = next((v for v in (h.get("highlight") or {}).values() if isinstance(v, list) and v), None)
        snippet = " […] ".join(_strip_html(x) for x in hl) if hl else \
            _strip_html(src.get("exact") or src.get("naive_lemmatizer") or "")[:300]
        lines.append(f"• {src.get('heRef', '')} | ref: {src.get('ref', '')}\n  {snippet}")
    return _clip("\n".join(lines))


_HEBREW = re.compile(r"[\u0590-\u05FF]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")


def _hebrew_version(ref):
    """(data, version) of the Hebrew text of a source: the Hebrew version first,
    then the original (which for the Kuzari or Moreh Nevukhim is Arabic)."""
    data, first = {}, None
    for which in ("hebrew", "source"):
        url = f"{SEFARIA}/api/v3/texts/{urllib.parse.quote(ref)}?version={which}&return_format=text_only"
        try:
            data = _get_json(url)
        except Exception:
            continue
        for v in data.get("versions") or []:
            lines = _flatten(v.get("text"))
            if lines and any(_HEBREW.search(l) for l in lines) and not any(_ARABIC.search(l) for l in lines):
                return data, v
            first = first or v
    return data, None


def text(ref):
    data, v = _hebrew_version(ref)
    if not v:
        return (f'לא נמצא טקסט עברי עבור "{ref}". אל תצטט אותו, או כתוב שלא אומת. '
                + " ".join(map(str, data.get("warnings") or [])))
    real = data.get("ref") or ref
    return _clip(
        f"{data.get('heRef', '')} (ref: {real}) — {v.get('versionTitle', '')}\n"
        f"קישור: {_link(real)}\n\n" + "\n".join(_flatten(v.get("text")))
    )


def links(ref, category=None):
    params = {"with_text": "0"}
    if category:
        params["category"] = category
    data = _get_json(f"{SEFARIA}/api/links/{urllib.parse.quote(ref)}?{urllib.parse.urlencode(params)}")
    if not isinstance(data, list) or not data:
        return "לא נמצאו קישורים למקור הזה."
    groups = {}
    for l in data:
        title = (l.get("collectiveTitle") or {}).get("he") or l.get("index_title") or ""
        groups.setdefault(f"{l.get('category', '')} — {title}", []).append(l.get("ref", ""))
    return _clip("\n".join(
        f"• {k}: {' ; '.join(refs[:15])}{' …' if len(refs) > 15 else ''}" for k, refs in groups.items()))


SEFARIA_MCP = "https://chat.sefaria.org/mcp"


def _mcp_call(tool, arguments):
    """One tools/call on Sefaria's public MCP server (stateless, no key)."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode("utf-8")
    req = urllib.request.Request(SEFARIA_MCP, data=body, headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "torani-helper/1.0",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read().decode("utf-8")
    events = [l[5:].strip() for l in raw.splitlines() if l.startswith("data:")]
    msg = json.loads(events[-1] if events else raw)
    if "error" in msg:
        raise RuntimeError(str(msg["error"])[:200])
    parts = (msg.get("result") or {}).get("content") or []
    out = "".join(p.get("text", "") for p in parts if p.get("type") == "text")
    try:
        return json.loads(out)
    except ValueError:
        return out


def semantic(query):
    """Search by meaning: Sefaria's own embeddings index (the Library Assistant's semantic_search)."""
    data = _mcp_call("semantic_search", {"query": query})
    if not isinstance(data, dict) or data.get("error"):
        return "החיפוש לפי משמעות לא זמין כרגע. השתמש ב-sefaria_search."
    lines, seen = [], set()
    for r in data.get("results") or []:
        ref = r.get("ref") or ""
        if not ref or ref in seen:
            continue
        seen.add(ref)
        snippet = " ".join(str(r.get("text") or "").split())[:300]
        lang = "" if r.get("language") == "he" else " [קטע באנגלית: שלוף ב-sefaria_text לנוסח העברי]"
        lines.append(f"• ref: {ref} ({r.get('primary_category', '')}){lang}\n  {snippet}")
    linked = [l.get("ref") for l in data.get("linked_refs") or [] if l.get("ref")]
    if linked:
        lines.append("מקורות שהתוצאות מצטטות: " + " ; ".join(dict.fromkeys(linked)))
    if not lines:
        return "לא נמצאו תוצאות. נסה ניסוח אחר, או sefaria_search."
    return _clip("\n".join(lines))


def validate(refs):
    """Which refs really exist in Sefaria (Sefaria's validate_refs)."""
    refs = [str(r).strip() for r in (refs or []) if str(r).strip()][:50]
    if not refs:
        return "אין הפניות לבדיקה."
    data = _mcp_call("validate_refs", {"refs": refs})
    if not isinstance(data, list):
        return f"הבדיקה נכשלה: {str(data)[:200]}"
    lines = []
    for r in data:
        if r.get("is_valid"):
            lines.append(f"✓ {r.get('input')} = {r.get('normalized')} ({r.get('hebrew', '')})")
        else:
            lines.append(f"✗ {r.get('input')}: לא קיים בספריא. אל תצטט ואל תכניס לדף.")
    return "\n".join(lines)


MANUSCRIPT_HOST = "manuscripts.sefaria.org"


def manuscript(ref, choice=None):
    """List the manuscripts of a passage; with choice, fetch that page image and send it."""
    data = _mcp_call("get_available_manuscripts", {"reference": ref})
    if not isinstance(data, list) or not data:
        return f'אין בספריא כתב יד או דפוס סרוק עבור "{ref}".'
    if not choice:
        lines = [f"כתבי יד ודפוסים עבור {ref}:"]
        for i, m in enumerate(data[:15], 1):
            info = m.get("manuscript") or {}
            lines.append(f"{i}) {info.get('he_title') or info.get('title', '')} | דף {m.get('page_id', '')} | {m.get('anchorRef', '')}")
        lines.append("כדי לשלוח תמונה, קרא שוב לכלי עם choice=המספר.")
        return "\n".join(lines)
    i = int(choice)
    if not 1 <= i <= len(data):
        return f"אין מספר {i}. יש {len(data)} אפשרויות."
    m = data[i - 1]
    url = str(m.get("image_url") or "")
    if urllib.parse.urlsplit(url).hostname != MANUSCRIPT_HOST:
        return "כתובת התמונה אינה של ספריא, לא הורדתי."
    info = m.get("manuscript") or {}
    req = urllib.request.Request(url, headers={"User-Agent": "torani-helper/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        img = r.read(15_000_000)
    name = re.sub(r"[^\w-]+", "-", f"{m.get('manuscript_slug', 'ms')}-{m.get('page_id', '')}").strip("-")[:60]
    path = _sheets_dir() / f"{name}.jpg"
    path.write_bytes(img)
    title = info.get("he_title") or info.get("title", "")
    return (f"{title}, דף {m.get('page_id', '')} (מכיל {m.get('anchorRef', '')}). "
            f"מקור התמונה: {info.get('source', '')}\n"
            f"כדי לשלוח אותה, כתוב בתשובה שלך את השורה הבאה בדיוק, בשורה נפרדת:\nMEDIA:{path}")


def _source_text(ref):
    """(hebrew title, ref, Hebrew text lines) of a source, from Sefaria."""
    data, v = _hebrew_version(ref)
    lines = _flatten(v.get("text")) if v else []
    return data.get("heRef") or ref, data.get("ref") or ref, lines


def _sheets_dir():
    home = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")
    d = home / "torani-sheets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _esc(s):
    return html.escape(str(s or ""))


def _items(value):
    """A list argument; a single value that came without its list is accepted."""
    if value in (None, ""):
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _texts(value):
    return [t for t in (str(x or "").strip() for x in _items(value)) if t]


def _numbers(value):
    return [int(x) for x in _items(value) if str(x).strip().isdigit()]


def _paragraphs(value):
    return "".join(f"<p>{_esc(t)}</p>" for t in re.split(r"\n+", str(value or "").strip()) if t.strip())


def sheet_html(title, intro, sources, answers=None, summary=None):
    """The sheet as HTML. sources: [(heading, he_ref, ref, lines, note[, questions])].

    Questions are numbered through the whole sheet, so that an answer, which
    comes after all the sources, can name the questions it answers.
    answers: [(text, [question numbers])].

    The body is dir='rtl' so punctuation, numbers and brackets sit right.
    MuPDF's HTML engine swaps left and right inside an RTL block, so the CSS
    asks for text-align: left to get the text flush right (measured, 1.26.3).
    """
    parts = [f"<h1>{_esc(title)}</h1>"]
    if intro:
        parts.append(f"<p class='intro'>{_esc(intro)}</p>")
    asked = 0
    for i, (heading, he_ref, ref, lines, note, *rest) in enumerate(sources, 1):
        if heading:
            parts.append(f"<h2>{_esc(heading)}</h2>")
        parts.append(f"<h3>{i}. {_esc(he_ref)}</h3>")
        if lines:
            body, used = [], 0
            for l in lines:
                l = re.sub(r'^\d+(:\d+)*\) ', '', l)
                if used + len(l) > MAX_QUOTE and body:
                    break
                body.append(l[:MAX_QUOTE])
                used += len(l)
            parts.append("<p class='src'>" + "<br/>".join(_esc(l) for l in body) + "</p>")
            if len(body) < len(lines):
                parts.append("<p class='note'>[המקור קוצר. ההמשך בקישור]</p>")
        else:
            parts.append("<p class='note'>[לא נמצא טקסט עברי בספריא. לא אומת]</p>")
        if note:
            parts.append(f"<p class='note'>{_esc(note)}</p>")
        parts.append(f"<p class='link' dir='ltr'><a href='{_esc(_link(ref))}'>{_esc(ref)}</a></p>")
        questions = rest[0] if rest else []
        if questions:
            parts.append("<div class='q'>" + "".join(
                f"<p><b>שאלה {n}:</b> {_esc(q)}</p>" for n, q in enumerate(questions, asked + 1)) + "</div>")
            asked += len(questions)
    if answers:
        parts.append("<h2>תשובות</h2>")
        for body, numbers in answers:
            if numbers:
                label = "תשובה לשאלה" if len(numbers) == 1 else "תשובה לשאלות"
                parts.append(f"<h3>{label} {', '.join(map(str, numbers))}</h3>")
            parts.append(_paragraphs(body))
    if str(summary or "").strip():
        parts.append("<h2>סיכום</h2>" + _paragraphs(summary))
    return "<html><body dir='rtl'>" + "\n".join(parts) + "</body></html>"


CSS = (
    "@font-face {font-family: david; src: url(DavidLibre-Regular.ttf);}"
    "@font-face {font-family: david; src: url(DavidLibre-Bold.ttf); font-weight: bold;}"
    "body {font-family: david; font-size: 13pt; line-height: 1.4;} p, h2, h3 {text-align: left;}"
    "h1 {font-size: 20pt; text-align: center;} h2 {font-size: 15pt; margin-top: 14pt;}"
    "h3 {font-size: 13pt; margin-bottom: 2pt;} p.src {margin-top: 2pt;}"
    "p.note, p.intro {font-size: 11pt;} p.link {font-size: 9pt; text-align: left;}"
    "div.q {background-color: #e6eef7; color: #1f3a5f; font-size: 11pt; padding: 5pt 10pt; margin: 4pt 0 14pt 0;}"
    "div.q p {margin: 2pt 0;}"
)


def write_pdf(markup, path):
    import fitz  # pymupdf, installed by patch-hermes.sh (patch 8)
    story = fitz.Story(html=markup, user_css=CSS, archive=fitz.Archive(str(FONTS)))
    writer = fitz.DocumentWriter(str(path))
    page = fitz.paper_rect("a4")
    where = page + (50, 50, -50, -50)
    more = 1
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()


def _build_sheet(title, intro, rows, replies, summary):
    """Write the PDF of these sheet_html() rows; return the line that sends it."""
    total = sum(len(r[5]) for r in rows)
    name = re.sub(r"[^\w\u0590-\u05FF-]+", "-", str(title or "sources")).strip("-")[:40] or "sources"
    path = _sheets_dir() / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.pdf"
    write_pdf(sheet_html(title, intro, rows, replies, summary), path)
    return (f"הדף מוכן: {len(rows)} מקורות{f', {total} שאלות' if total else ''}. כדי לשלוח אותו, כתוב בתשובה שלך את השורה הבאה "
            f"בדיוק כמו שהיא, בשורה נפרדת:\nMEDIA:{path}")


def make_sheet(title, sources, intro=None, answers=None, summary=None):
    """Build the PDF; return the reply line that sends it, or an error."""
    if not sources:
        return "אין מקורות לדף."
    rows, missing = [], []
    for s in sources[:60]:
        ref = str((s or {}).get("ref") or "").strip()
        if not ref:
            continue
        try:
            he_ref, real, lines = _source_text(ref)
        except Exception:
            he_ref, real, lines = ref, ref, []
        if not lines:
            missing.append(ref)
        rows.append((s.get("heading"), he_ref, real, lines, s.get("note"), _texts(s.get("questions"))))
    total = sum(len(r[5]) for r in rows)
    replies, unknown = [], set()
    for a in _items(answers):
        a = a if isinstance(a, dict) else {"text": a}
        body, numbers = str(a.get("text") or "").strip(), _numbers(a.get("answers_questions"))
        unknown |= {n for n in numbers if not 1 <= n <= total}
        if body:
            replies.append((body, [n for n in numbers if 1 <= n <= total]))
    msg = _build_sheet(title, intro, rows, replies, summary)
    if missing:
        msg += "\nמקורות שלא נמצא להם טקסט (סומנו בדף כלא מאומתים): " + "; ".join(missing)
    if unknown:
        msg += f"\nבתשובות צוינו מספרי שאלות שאינם בדף, והם הושמטו: {', '.join(map(str, sorted(unknown)))}"
    return msg


def _h_pdf(args, **kw):
    try:
        return make_sheet(args.get("title"), args.get("sources") or [], args.get("intro"),
                          args.get("answers"), args.get("summary"))
    except Exception as exc:
        return f"שגיאה ביצירת הדף: {type(exc).__name__}: {str(exc)[:200]}"


def _session_key():
    from gateway.session_context import get_session_env
    return get_session_env("HERMES_SESSION_KEY", "")


def _h_study(args, **kw):
    try:
        return study.run(_session_key(), args, _source_text,
                         lambda title, rows, replies, summary: _build_sheet(title, None, rows, replies, summary))
    except Exception as exc:
        return f"שגיאה בכלי הלימוד: {type(exc).__name__}: {str(exc)[:200]}"


def _safe(fn, args, *keys):
    try:
        return (study.search_gate(_session_key(), args.get("learner_asked"))
                or fn(*(args.get(k) for k in keys)))
    except Exception as exc:
        return f"שגיאה בגישה לספריא: {type(exc).__name__}: {str(exc)[:200]}"


def _h_search(args, **kw):
    q = str(args.get("query") or "").strip()
    if not q:
        return "חסרות מילות חיפוש (query)."
    return _safe(search, {**args, "query": q}, "query", "category", "size")


def _h_semantic(args, **kw):
    q = str(args.get("query") or "").strip()
    if not q:
        return "חסר תיאור לחיפוש (query)."
    return _safe(semantic, {**args, "query": q}, "query")


def _h_validate(args, **kw):
    try:
        return validate(args.get("refs") or [])
    except Exception as exc:
        return f"שגיאה בגישה לספריא: {type(exc).__name__}: {str(exc)[:200]}"


def _h_manuscript(args, **kw):
    ref = str(args.get("ref") or "").strip()
    if not ref:
        return "חסר ref."
    try:
        return manuscript(ref, args.get("choice"))
    except Exception as exc:
        return f"שגיאה בגישה לספריא: {type(exc).__name__}: {str(exc)[:200]}"


def _h_text(args, **kw):
    ref = str(args.get("ref") or "").strip()
    return _safe(text, {**args, "ref": ref}, "ref") if ref else "חסר ref."


def _h_links(args, **kw):
    ref = str(args.get("ref") or "").strip()
    return _safe(links, {**args, "ref": ref}, "ref", "category") if ref else "חסר ref."


SEMANTIC_SCHEMA = {
    "name": "sefaria_semantic",
    "description": (
        "חיפוש לפי משמעות בכל ספריית ספריא (האינדקס הסמנטי של ספריא עצמה). מוצא מקורות שעוסקים ברעיון "
        "גם כשהמילים שונות, למשל 'קינמון' מביא גם בשמים וקטורת. כתוב משפט שמתאר את הרעיון, בעברית או באנגלית. "
        "מתאים כחיפוש ראשון בנושא, ואחריו sefaria_search למילים מדויקות. מחזיר עד 10 מקורות עם ref וקטע, "
        "ומקורות שהם מצטטים."
    ),
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "משפט שמתאר את הרעיון שמחפשים"}},
        "required": ["query"],
    },
}
VALIDATE_SCHEMA = {
    "name": "sefaria_validate",
    "description": (
        "בודק שהפניות (ref של ספריא) באמת קיימות, ומחזיר את השם התקני והעברי. "
        "חובה לפני שמכניסים מקור לדף או מזכירים מראה מקום שלא הגיע ישירות מכלי של ספריא. "
        "הפניה שסומנה ✗ לא נכנסת."
    ),
    "parameters": {
        "type": "object",
        "properties": {"refs": {"type": "array", "items": {"type": "string"}, "description": "עד 50 הפניות באנגלית"}},
        "required": ["refs"],
    },
}
MANUSCRIPT_SCHEMA = {
    "name": "sefaria_manuscript",
    "description": (
        "כתבי יד ודפוסים ראשונים סרוקים של מקור (למשל כתב יד לנינגרד לתנ\"ך, דפוס ונציה לתלמוד). "
        "בלי choice מחזיר רשימה; עם choice מוריד את תמונת הדף ומחזיר שורת MEDIA לשליחה. "
        "השתמש כשהלומד מבקש לראות את המקור בכתב יד, או כשנוסח כתב היד חשוב לדיון."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "ref": {"type": "string", "description": "ref של ספריא באנגלית"},
            "choice": {"type": "integer", "description": "אופציונלי: מספר כתב היד מהרשימה, כדי לשלוח את התמונה"},
        },
        "required": ["ref"],
    },
}
SEARCH_SCHEMA = {
    "name": "sefaria_search",
    "description": (
        "חיפוש טקסט מלא בכל ספריית ספריא (תנ\"ך, חז\"ל, הלכה, מוסר, חסידות, קבלה, הרב קוק ועוד). "
        "חפש מילים בעברית כפי שהן מופיעות במקורות (למשל 'שולחן', 'עשית שלחן'). "
        "מחזיר רשימת מקורות עם ref (באנגלית) וקטע. השתמש ב-ref כדי לשלוף את הטקסט המלא."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "מילות החיפוש בעברית"},
            "category": {"type": "string", "description": "אופציונלי: קטגוריה בספריא באנגלית, למשל Tanakh, Talmud, Midrash, Halakhah, Kabbalah, Chasidut, Musar, Jewish Thought"},
            "size": {"type": "integer", "description": "מספר תוצאות (ברירת מחדל 20, עד 25)"},
        },
        "required": ["query"],
    },
}
TEXT_SCHEMA = {
    "name": "sefaria_text",
    "description": (
        "שליפת הטקסט המקורי של מקור לפי ref של ספריא (באנגלית, למשל 'Exodus 25:23', "
        "'Rashi on Exodus 25:35:1'). חובה לשלוף את הטקסט לפני שמצטטים אותו. מחזיר גם קישור לספריא."
    ),
    "parameters": {"type": "object", "properties": {"ref": {"type": "string"}}, "required": ["ref"]},
}
LINKS_SCHEMA = {
    "name": "sefaria_links",
    "description": "המקורות המקושרים למקור (מפרשים, מדרשים, הלכה, חסידות) לפי ref של ספריא. כדי למצוא מה המפרשים אומרים על פסוק.",
    "parameters": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "category": {"type": "string", "description": "אופציונלי: Commentary, Midrash, Halakhah, Chasidut, Kabbalah, Talmud"},
        },
        "required": ["ref"],
    },
}

PDF_SCHEMA = {
    "name": "sefaria_pdf",
    "description": (
        "בונה דף מקורות ב-PDF בעברית ושולח אותו לקבוצה. מקבל כותרת ורשימת מקורות (ref של ספריא), "
        "שולף בעצמו את הטקסט המדויק של כל מקור ומוסיף קישור לספריא. אפשר לחלק את המקורות לפרקים "
        "עם heading (למשל לפי שש השאלות), ולהוסיף לכל מקור הערה קצרה. "
        "לדף שמסכם לימוד: questions הן השאלות שנשאלו על כל מקור, והן מופיעות מיד אחריו בעיצוב נפרד; "
        "answers הן התשובות, ו-summary הוא הסיכום שבסוף הדף. השאלות ממוספרות ברצף לאורך כל הדף: "
        "אם למקור הראשון יש 2 שאלות, השאלה הראשונה של המקור השני היא מספר 3. "
        "אחרי הקריאה, העתק לתשובה שלך את שורת ה-MEDIA שהכלי מחזיר."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "כותרת הדף, למשל 'השולחן: לימוד תורני סביבתי'"},
            "intro": {"type": "string", "description": "אופציונלי: פסקת פתיחה קצרה"},
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "ref": {"type": "string", "description": "ref של ספריא באנגלית"},
                        "heading": {"type": "string", "description": "אופציונלי: כותרת פרק שנפתח לפני המקור הזה"},
                        "note": {"type": "string", "description": "אופציונלי: שורת הסבר אחרי המקור"},
                        "questions": {"type": "array", "items": {"type": "string"},
                                      "description": "אופציונלי: השאלות שנשאלו על המקור הזה, לפי הסדר, בלי מספור"},
                    },
                    "required": ["ref"],
                },
            },
            "answers": {
                "type": "array",
                "description": "אופציונלי: תשובות שעלו בלימוד. תשובה אחת יכולה לענות על כמה שאלות ממקורות שונים",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "התשובה"},
                        "answers_questions": {"type": "array", "items": {"type": "integer"},
                                              "description": "מספרי השאלות שהתשובה עונה עליהן, לפי המספור הרציף בדף"},
                    },
                    "required": ["text"],
                },
            },
            "summary": {"type": "string", "description": "אופציונלי: סיכום שמציג תמונה שלמה לאור כל מה שנלמד"},
        },
        "required": ["title", "sources"],
    },
}

# Accepted by the three Sefaria tools; see study.search_gate().
for _schema in (SEARCH_SCHEMA, SEMANTIC_SCHEMA, TEXT_SCHEMA, LINKS_SCHEMA):
    _schema["parameters"]["properties"]["learner_asked"] = {
        "type": "boolean",
        "description": "רק בשלב השאלות של לימוד: true אם הלומד ביקש במפורש תשובה, הסבר או חיפוש. שאלה על המקור אינה בקשה כזו",
    }

_TOOLS = (
    ("sefaria_search", SEARCH_SCHEMA, _h_search, "🔎"),
    ("sefaria_semantic", SEMANTIC_SCHEMA, _h_semantic, "🧭"),
    ("sefaria_text", TEXT_SCHEMA, _h_text, "📖"),
    ("sefaria_links", LINKS_SCHEMA, _h_links, "🔗"),
    ("sefaria_validate", VALIDATE_SCHEMA, _h_validate, "✅"),
    ("sefaria_manuscript", MANUSCRIPT_SCHEMA, _h_manuscript, "📜"),
    ("sefaria_pdf", PDF_SCHEMA, _h_pdf, "📄"),
    ("torani_study", study.SCHEMA, _h_study, "📚"),
)


def register(ctx) -> None:
    for name, schema, handler, emoji in _TOOLS:
        ctx.register_tool(name=name, toolset="sefaria", schema=schema, handler=handler, emoji=emoji)
