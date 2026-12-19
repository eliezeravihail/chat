"""Sefaria tools for the Torani helper (copied into hermes' plugins/ by patch-hermes.sh).

Three tools on Sefaria's public API, no key needed:
- sefaria_search: full-text search in the whole library
- sefaria_text: the exact text of a source by its ref, with a link
- sefaria_links: the sources linked to a ref (commentaries, midrash, halakha...)

The toolset is "sefaria". Only Torani gets it: aharon_souls.toolsets_for()
adds it for Torani's sessions and removes it for every other helper.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

SEFARIA = "https://www.sefaria.org"
MAX_CHARS = 8000
TIMEOUT = 25


def _clip(s, n=MAX_CHARS):
    return s if len(s) <= n else s[:n] + "\n…[קוצר]"


def _strip_html(s):
    return re.sub(r"<[^>]+>", "", str(s or "")).replace("&nbsp;", " ").strip()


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


def search(query, category=None, size=12):
    size = max(1, min(int(size or 12), 25))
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


def text(ref):
    url = f"{SEFARIA}/api/v3/texts/{urllib.parse.quote(ref)}?version=source&return_format=text_only"
    data = _get_json(url)
    versions = data.get("versions") or []
    if not versions:
        return f'לא נמצא טקסט עבור "{ref}". ' + " ".join(map(str, data.get("warnings") or []))
    v = versions[0]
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
        f"• {k}: {' ; '.join(refs[:5])}{' …' if len(refs) > 5 else ''}" for k, refs in groups.items()))


def _safe(fn, args, *keys):
    try:
        return fn(*(args.get(k) for k in keys))
    except Exception as exc:
        return f"שגיאה בגישה לספריא: {type(exc).__name__}: {str(exc)[:200]}"


def _h_search(args, **kw):
    q = str(args.get("query") or "").strip()
    if not q:
        return "חסרות מילות חיפוש (query)."
    return _safe(search, {**args, "query": q}, "query", "category", "size")


def _h_text(args, **kw):
    ref = str(args.get("ref") or "").strip()
    return _safe(text, {"ref": ref}, "ref") if ref else "חסר ref."


def _h_links(args, **kw):
    ref = str(args.get("ref") or "").strip()
    return _safe(links, {**args, "ref": ref}, "ref", "category") if ref else "חסר ref."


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
            "size": {"type": "integer", "description": "מספר תוצאות (ברירת מחדל 12, עד 25)"},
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

_TOOLS = (
    ("sefaria_search", SEARCH_SCHEMA, _h_search, "🔎"),
    ("sefaria_text", TEXT_SCHEMA, _h_text, "📖"),
    ("sefaria_links", LINKS_SCHEMA, _h_links, "🔗"),
)


def register(ctx) -> None:
    for name, schema, handler, emoji in _TOOLS:
        ctx.register_tool(name=name, toolset="sefaria", schema=schema, handler=handler, emoji=emoji)
