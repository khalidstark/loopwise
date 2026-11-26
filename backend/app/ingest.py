"""Turn an uploaded file into slides, and search them."""
from __future__ import annotations

import io
import math
import re
from collections import Counter


def _clean(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split_title(text: str, fallback: str) -> tuple[str, str]:
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines:
        return fallback, ""
    title = lines[0].lstrip("# ").strip()
    if len(title) > 90:
        return fallback, text
    return title, _clean("\n".join(text.split("\n")[text.split("\n").index(lines[0]) + 1 :]))


def from_pdf(data: bytes) -> list[dict]:
    from . import deck

    return deck.read_pdf(data)[0]


def from_pptx(data: bytes) -> list[dict]:
    from pptx import Presentation

    slides = []
    for index, slide in enumerate(Presentation(io.BytesIO(data)).slides, start=1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None and slide.shapes.title.has_text_frame else ""
        parts = []
        for shape in slide.shapes:
            if shape == slide.shapes.title or not shape.has_text_frame:
                continue
            text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text.strip())
            if text:
                parts.append(text)
        if title or parts:
            slides.append({"title": title or f"Slide {index}", "body": _clean("\n\n".join(parts))})
    return slides


def from_text(text: str) -> list[dict]:
    """Split on '---' lines or markdown headings; otherwise on blank-line blocks of a sensible size."""
    text = _clean(text)
    if re.search(r"^\s*-{3,}\s*$", text, flags=re.M):
        chunks = re.split(r"^\s*-{3,}\s*$", text, flags=re.M)
    elif len(re.findall(r"^#{1,3} ", text, flags=re.M)) >= 2:
        chunks = re.split(r"(?=^#{1,3} )", text, flags=re.M)
    else:
        chunks, current = [], ""
        for block in text.split("\n\n"):
            if len(current) + len(block) > 900 and current:
                chunks.append(current)
                current = block
            else:
                current = f"{current}\n\n{block}" if current else block
        if current:
            chunks.append(current)
    slides = []
    for index, chunk in enumerate((c for c in chunks if c.strip()), start=1):
        title, body = _split_title(_clean(chunk), f"Section {index}")
        slides.append({"title": title, "body": body})
    return slides


def parse_upload(filename: str, data: bytes) -> list[dict]:
    name = filename.lower()
    if name.endswith(".pdf"):
        return from_pdf(data)
    if name.endswith(".pptx"):
        return from_pptx(data)
    return from_text(data.decode("utf-8", errors="replace"))


def read_deck(filename: str, data: bytes) -> dict:
    """Slides plus, when the file has pages to keep, the deck itself: its theme, background and PDF."""
    from . import deck

    name = filename.lower()
    pdf = data if name.endswith(".pdf") else deck.pptx_to_pdf(data) if name.endswith(".pptx") else None
    if pdf:
        slides, theme, background = deck.read_pdf(pdf)
        if name.endswith(".pptx"):  # PowerPoint knows its own titles better than a guess from font sizes
            for slide, own in zip(slides, _pptx_titles(data)):
                slide["title"] = own or slide["title"]
        return {"slides": slides, "theme": theme, "background": background, "pdf": pdf}
    return {"slides": parse_upload(filename, data), "theme": None, "background": None, "pdf": None}


def _pptx_titles(data: bytes) -> list[str]:
    from pptx import Presentation

    return [s.shapes.title.text.strip() if s.shapes.title is not None and s.shapes.title.has_text_frame else "" for s in Presentation(io.BytesIO(data)).slides]


def file_text(filename: str, data: bytes) -> str:
    """Plain text of any supported file (for quiz import)."""
    if filename.lower().endswith(".pdf"):
        import pymupdf

        doc = pymupdf.open(stream=data, filetype="pdf")
        if len(doc) > 60:
            raise ValueError("Too many pages for a quiz or assignment sheet.")
        return _clean("\n\n".join(page.get_text("text") for page in doc))
    return "\n\n".join(f"{s['title']}\n{s['body']}" for s in parse_upload(filename, data))


# --- lexical search (BM25) over a lesson's slides: the Analyst's lookup tool ---

def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[\w']+", text.lower()) if len(t) > 1]


def search(slides: list[dict], query: str, k: int = 4) -> list[dict]:
    docs = [_tokens(f"{s.get('title', '')} {s.get('title', '')} {s.get('body', '')}") for s in slides]
    if not docs:
        return []
    avg = sum(len(d) for d in docs) / len(docs) or 1
    df = Counter(t for d in docs for t in set(d))
    scores = []
    terms = _tokens(query)
    for slide, doc in zip(slides, docs):
        tf = Counter(doc)
        score = 0.0
        for term in terms:
            if term not in tf:
                continue
            idf = math.log(1 + (len(docs) - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * len(doc) / avg))
        scores.append((score, slide))
    scores.sort(key=lambda pair: -pair[0])
    return [{"position": s["position"], "title": s["title"], "score": round(score, 2)} for score, s in scores[:k] if score > 0]
