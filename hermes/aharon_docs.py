"""Aharon: documents the user sends.

Hermes tells the model to "extract the text yourself with the terminal tool",
but Aharon has no tools. DeepSeek then returns nothing, Hermes falls back to
weaker models, and they answer with fragments of the system's own wrappers.

So the gateway reads the document itself:
  - PDF and DOCX: the text goes to the model inline, inside the user's turn.
  - Anything it cannot read (scanned PDF, spreadsheet, archive, ...): the user
    gets an automatic reply and the model never sees the turn.

PDF text is rebuilt from character positions and passed through the bidi
algorithm, because PDF text comes out in visual order: plain extraction turns
Hebrew lines into reversed word order.
"""
import os
import re

MAX_CHARS = 20000
UNREADABLE_REPLY = (
    "קיבלתי את הקובץ, אבל אין לי אפשרות לקרוא את התוכן שלו. "
    "אם תרצה, שלח את הטקסט עצמו כהודעה, או ספר לי במילים מה כתוב בו."
)
_HEB = re.compile(r"[֐-׿]")
_cache = {}


def _pdf_text(path):
    import fitz  # pymupdf
    from bidi import get_display

    lines = []
    with fitz.open(path) as doc:
        for page in doc:
            for block in page.get_text("rawdict")["blocks"]:
                for line in block.get("lines", []):
                    chars = [c for s in line["spans"] for c in s["chars"]]
                    chars.sort(key=lambda c: c["bbox"][0])
                    visual = "".join(c["c"] for c in chars)
                    lines.append(get_display(visual, base_dir="R") if _HEB.search(visual) else visual)
    return "\n".join(lines)


def _docx_text(path):
    import docx

    return "\n".join(_blocks(docx.Document(path)))


def _blocks(container):
    """Paragraphs and tables in reading order; a table row is one line."""
    for block in container.iter_inner_content():
        if not hasattr(block, "rows"):
            yield block.text
            continue
        for row in block.rows:
            cells = []
            for cell in row.cells:
                if not cells or cell._tc is not cells[-1]._tc:      # a merged cell is repeated
                    cells.append(cell)
            yield " | ".join(" ".join(" ".join(_blocks(c)).split()) for c in cells)


def extract(path, mtype=""):
    """The document's text, or None when it can't be read."""
    if path in _cache:
        return _cache[path]
    ext = os.path.splitext(path)[1].lower()
    mtype = mtype or ""
    text = None
    try:
        if ext == ".pdf" or mtype == "application/pdf":
            text = _pdf_text(path)
        elif ext == ".docx" or "wordprocessingml" in mtype:
            text = _docx_text(path)
    except Exception:
        text = None
    text = (text or "").strip() or None
    _cache[path] = text
    return text


def note(display_name, path, mtype):
    """Context note with the text inlined, or None when it can't be read."""
    text = extract(path, mtype)
    if text is None:
        return None
    cut = ""
    if len(text) > MAX_CHARS:
        text, cut = text[:MAX_CHARS], "\n[...the rest of the document was cut for length]"
    return (
        f"[The user sent a document: '{display_name}'. Its text follows.]\n"
        f"<document>\n{text}{cut}\n</document>"
    )


def unreadable_reply(event, is_media):
    """UNREADABLE_REPLY when the event carries a document we can't read.

    is_media(i) says whether attachment i is image/audio/video, which Hermes
    handles elsewhere. Text files are inlined by Hermes itself.
    """
    urls = getattr(event, "media_urls", None) or []
    types = getattr(event, "media_types", None) or []
    for i, path in enumerate(urls):
        if is_media(i):
            continue
        mtype = types[i] if i < len(types) else ""
        if mtype.startswith("text/") or os.path.splitext(path)[1].lower() in {
            ".txt", ".md", ".csv", ".log", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg"
        }:
            continue
        if extract(path, mtype) is None:
            return UNREADABLE_REPLY
    return None
