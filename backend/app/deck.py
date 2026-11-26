"""The lesson deck as the teacher made it.

An uploaded PDF (or a PowerPoint converted to PDF) is kept as it is: every original
slide is shown and exported from its own page. From the deck we read a *theme*
(page size, the shared background, where titles sit, fonts sizes and colours), and
slides the agents add are drawn onto that theme so they look like part of the deck.
Lessons without a file (pasted text, the built-in demo) get Loopwise's own theme.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import shutil
import statistics
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf

from . import db

VERSION = 11  # bump to drop cached slide images after a change to the drawing code
PAGE_NUMBER = re.compile(r"^\s*(\d+)(\s*/\s*\d+)?\s*$")


MAX_PAGES = 200
PIXELS = 2_200_000  # no page is ever drawn bigger than this, whatever its size on paper


def _zoom(rect: pymupdf.Rect, width: int) -> float:
    """Scale to reach `width` pixels across, held under the pixel budget."""
    area = max(rect.width * rect.height, 1.0)
    return min(width / max(rect.width, 1.0), (PIXELS / area) ** 0.5)


def lesson_dir(lesson_id: int) -> Path:
    path = db.DATA_DIR / "decks" / str(lesson_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def drop(lesson_id: int) -> None:
    shutil.rmtree(db.DATA_DIR / "decks" / str(lesson_id), ignore_errors=True)


# ---------- reading a deck ----------

def pptx_to_pdf(data: bytes) -> bytes | None:
    """PowerPoint to PDF through LibreOffice, when it is installed. None otherwise."""
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office and Path("/Applications/LibreOffice.app/Contents/MacOS/soffice").exists():
        office = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    if not office:
        return None
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "deck.pptx"
        source.write_bytes(data)
        try:
            subprocess.run(
                [office, f"-env:UserInstallation=file://{folder}/profile", "--headless", "--convert-to", "pdf", "--outdir", folder, str(source)],
                capture_output=True, timeout=120, check=True,
            )
            return (Path(folder) / "deck.pdf").read_bytes()
        except Exception:
            return None


def _hex(color: int) -> str:
    return f"#{color:06x}"


def _is_grey(color: int) -> bool:
    r, g, b = color >> 16 & 255, color >> 8 & 255, color & 255
    return max(r, g, b) - min(r, g, b) < 28


def _spans(page: pymupdf.Page) -> list[dict[str, Any]]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                if span["text"].strip():
                    out.append({"box": span["bbox"], "size": span["size"], "color": span["color"], "flags": span["flags"], "text": span["text"], "font": span["font"]})
    return out


def _serif(span: dict[str, Any]) -> bool:
    name = span["font"].lower()
    if re.search(r"sans|nimbussan|helv|arial|calibri|verdana|tahoma|segoe|roboto|lato|inter|gothic|grotesk|futura|avenir|univers|frutiger|myriad|open|source|noto|ubuntu|trebuchet|century ?gothic|cmss|lmss", name):
        return False
    if re.search(r"times|serif|roman|georgia|garamond|palatino|cambria|book|minion|charter|cmr|lmr|nimbusrom|baskerville|didot|caslon", name):
        return True
    return bool(span["flags"] & 4)


def _serif_share(spans: list[dict[str, Any]]) -> float:
    """Share of running text (not code) set in a serif face, counted by characters."""
    prose = [s for s in spans if not s["flags"] & 8 and not re.search(r"mono|courier|consol|menlo|typewriter|cmtt|lmtt", s["font"].lower())]
    total = sum(len(s["text"]) for s in prose)
    return sum(len(s["text"]) for s in prose if _serif(s)) / total if total else 0.0


def _mode(values: list, default=None):
    return Counter(values).most_common(1)[0][0] if values else default


def read_pdf(data: bytes) -> tuple[list[dict[str, Any]], dict[str, Any], bytes]:
    """Slides (title, body, page), the deck's theme, and its shared background as PNG."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    if not 0 < len(doc) <= MAX_PAGES:
        raise ValueError(f"A deck can have up to {MAX_PAGES} pages.")
    width, height = doc[0].rect.width, doc[0].rect.height
    if not (36 <= width <= 6000 and 36 <= height <= 6000 and 0.4 <= width / height <= 3.6):
        raise ValueError("That page size is not a slide.")
    pages = [(_spans(page), page.rect) for page in doc]

    weights: Counter = Counter()
    for spans, _ in pages:
        for s in spans:
            weights[round(s["size"] * 2) / 2] += len(s["text"])
    body_size = max(weights.most_common(1)[0][0] if weights else 0, height / 25)

    # the title of a page: the biggest text in its top part, clearly bigger than body text
    titles: list[dict[str, Any] | None] = []
    for spans, rect in pages:
        top = [s for s in spans if s["box"][1] < rect.height * 0.42 and s["size"] >= body_size * 1.12]
        if not top:
            titles.append(None)
            continue
        size = max(s["size"] for s in top)
        first = min((s for s in top if s["size"] >= size - 0.3), key=lambda s: s["box"][1])
        line = [s for s in top if abs(s["size"] - size) < 0.4 and s["box"][1] < first["box"][3] + size * 1.6]
        titles.append({
            "text": re.sub(r"\s+", " ", " ".join(s["text"].strip() for s in sorted(line, key=lambda s: (round(s["box"][1] / 3), s["box"][0])))).strip(),
            "x0": min(s["box"][0] for s in line), "x1": max(s["box"][2] for s in line),
            "y0": min(s["box"][1] for s in line), "y1": max(s["box"][3] for s in line), "size": size, "color": first["color"],
            "bold": bool(first["flags"] & 16),
        })
    found = [t for t in titles if t]
    if found:
        y0 = statistics.median(t["y0"] for t in found)
        regular = [t for t in found if abs(t["y0"] - y0) < height * 0.05] or found
        centred = statistics.pstdev([t["x0"] for t in regular]) > width * 0.03 and abs(statistics.median((t["x0"] + t["x1"]) / 2 for t in regular) - width / 2) < width * 0.06
        title = {
            "x": min(t["x0"] for t in regular), "y0": y0, "y1": statistics.median(min(t["y1"], t["y0"] + t["size"] * 1.4) for t in regular),
            "size": statistics.median(t["size"] for t in regular), "color": _hex(_mode([t["color"] for t in regular])),
            "bold": _mode([t["bold"] for t in regular]), "align": "center" if centred else "left",
        }
    else:
        title = {"x": width * 0.06, "y0": height * 0.07, "y1": height * 0.07 + body_size * 1.7, "size": body_size * 1.4, "color": "#000000", "bold": True, "align": "left"}

    # footer: text low on the page that repeats across pages (page numbers count as the same text)
    low: Counter = Counter()
    for spans, rect in pages:
        for key in {re.sub(r"\d+", "#", s["text"].strip()) for s in spans if s["box"][1] > rect.height * 0.86}:
            low[key] += 1
    repeated = {key for key, n in low.items() if n >= max(2, len(pages) * 0.5)}
    footer_top, number = height, None
    numbers = []
    for spans, rect in pages:
        for s in spans:
            if s["box"][1] > rect.height * 0.86 and re.sub(r"\d+", "#", s["text"].strip()) in repeated:
                footer_top = min(footer_top, s["box"][1])
                if PAGE_NUMBER.match(s["text"]):
                    numbers.append(s)
    if numbers:
        sample = numbers[len(numbers) // 2]
        number = {
            "x0": min(s["box"][0] for s in numbers), "x1": max(s["box"][2] for s in numbers), "y0": sample["box"][1], "y1": sample["box"][3],
            "size": sample["size"], "color": _hex(sample["color"]), "of": bool(PAGE_NUMBER.match(sample["text"]).group(2)),
            "right": statistics.pstdev([s["box"][2] for s in numbers]) <= statistics.pstdev([s["box"][0] for s in numbers]) + 0.01,
        }
    if footer_top >= height:
        footer_top = height * 0.95

    body_spans = [s for spans, _ in pages for s in spans if abs(s["size"] - body_size) < body_size * 0.25 and title["y1"] < s["box"][1] < footer_top]
    colors = Counter()
    for s in body_spans:
        colors[s["color"]] += len(s["text"])
    text_color = colors.most_common(1)[0][0] if colors else 0
    accents = [c for c, _ in colors.most_common() if c != text_color and not _is_grey(c)]
    left = sorted(s["box"][0] for s in body_spans)
    margin = left[len(left) // 10] if left else width * 0.08
    margin = min(max(margin, width * 0.04), width * 0.14)
    theme = {
        "width": width, "height": height, "title": title, "body_size": body_size, "text": _hex(text_color),
        "accent": _hex(accents[0]) if accents else title["color"], "alert": _hex(accents[1]) if len(accents) > 1 else title["color"],
        "keyword_bold": not accents, "serif": _serif_share(body_spans) > 0.5,
        "margin": margin, "content_top": title["y1"] + body_size * 0.9, "content_bottom": footer_top - body_size * 0.5, "number": number, "pages": len(pages),
    }

    slides = []
    for index, ((spans, rect), found_title) in enumerate(zip(pages, titles), start=1):
        regular_title = found_title if found_title and abs(found_title["y0"] - title["y0"]) < height * 0.08 else None
        top = regular_title["y1"] + 0.5 if regular_title else title["y0"] - 1
        body = doc[index - 1].get_text("text", clip=pymupdf.Rect(0, top, rect.width, footer_top - 0.5), sort=True)
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(line.strip() for line in body.split("\n"))).strip()
        name = (regular_title or found_title or {}).get("text") or (body.split("\n")[0][:80] if body else f"Slide {index}")
        slides.append({"title": name[:140], "body": body, "page": index - 1})
    # text that sits in the same place on most pages (author, course name) belongs to the background
    seen: Counter = Counter()
    for spans, _ in pages:
        for key in {(s["text"].strip(), round(s["box"][0] / 2), round(s["box"][1] / 2)) for s in spans}:
            seen[key] += 1
    shared = {key for key, n in seen.items() if n >= max(2, len(pages) * 0.6)}
    return slides, theme, _background(doc, theme, shared)


def _background(doc: pymupdf.Document, theme: dict[str, Any], shared: set) -> bytes:
    """What every slide shares: each page with its own text taken off, then the per-pixel median of the pages."""
    import numpy

    zoom = _zoom(doc[0].rect, 1400)
    picks = list(range(len(doc)))
    if len(picks) > 3:
        picks = picks[1:]  # the first page is usually a title page with its own layout
    step = max(1, len(picks) // 16)
    frames = []
    for index in picks[::step][:16]:
        page = doc[index]
        for s in _spans(page):
            if (s["text"].strip(), round(s["box"][0] / 2), round(s["box"][1] / 2)) not in shared:
                page.add_redact_annot(pymupdf.Rect(s["box"]), fill=False)
        page.apply_redactions(images=0, graphics=0)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        frame = numpy.frombuffer(pix.samples, dtype=numpy.uint8).reshape(pix.height, pix.width, 3)
        if frames and frame.shape != frames[0].shape:
            continue
        frames.append(frame)
    stack = numpy.stack(frames)
    image = numpy.median(stack, axis=0).astype(numpy.uint8) if len(frames) > 1 else frames[0].copy()
    values, counts = numpy.unique(image.reshape(-1, 3)[::7], axis=0, return_counts=True)
    paper = values[counts.argmax()]
    if len(frames) > 2:  # pixels the pages do not agree on are slide content, not background
        agree = (numpy.abs(stack.astype(numpy.int16) - image.astype(numpy.int16)).max(axis=3) <= 14).mean(axis=0)
        image[agree < 0.6] = paper
    # a content area that is nearly one flat colour is made fully flat (drops faint leftovers of boxes and shadows)
    y0, y1 = int(theme["content_top"] * zoom), int(theme["content_bottom"] * zoom)
    area = image[y0:y1]
    values, counts = numpy.unique(area.reshape(-1, 3), axis=0, return_counts=True)
    main = values[counts.argmax()].astype(int)
    close = (numpy.abs(area.astype(int) - main).max(axis=2) <= 8).mean()
    if close >= 0.85:
        image[y0:y1] = main.astype(numpy.uint8)
    pix = pymupdf.Pixmap(pymupdf.csRGB, image.shape[1], image.shape[0], image.tobytes(), False)
    return pix.tobytes("png")


def house_theme(lesson_title: str) -> tuple[dict[str, Any], bytes]:
    """Loopwise's own slide look, for lessons that came in as text."""
    width, height = 720.0, 405.0
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    page.draw_rect(pymupdf.Rect(0, 0, width, 9), color=None, fill=(0.094, 0.169, 0.329))
    page.draw_rect(pymupdf.Rect(44, 84, 104, 88), color=None, fill=(1, 0.847, 0.29))
    page.draw_line((44, height - 30), (width - 44, height - 30), color=(0.85, 0.87, 0.91), width=0.7)
    page.insert_text((44, height - 15), lesson_title[:70], fontsize=8.5, color=(0.42, 0.46, 0.55), fontname="helv")
    theme = {
        "width": width, "height": height,
        "title": {"x": 44, "y0": 32, "y1": 74, "size": 32, "color": "#182b54", "bold": True, "align": "left"},
        "body_size": 20, "text": "#1c2333", "accent": "#1f4fd1", "alert": "#c8321e", "keyword_bold": True, "serif": False,
        "margin": 44, "content_top": 106, "content_bottom": height - 38,
        "number": {"x0": width - 100, "x1": width - 44, "y0": height - 24, "y1": height - 13, "size": 8.5, "color": "#6b7590", "of": False, "right": True},
        "pages": 0, "house": True,
    }
    return theme, page.get_pixmap(matrix=pymupdf.Matrix(1600 / width, 1600 / width), alpha=False).tobytes("png")


def save(lesson_id: int, theme: dict[str, Any], background: bytes, source: bytes | None) -> None:
    folder = lesson_dir(lesson_id)
    (folder / "theme.json").write_text(json.dumps(theme))
    (folder / "background.png").write_bytes(background)
    if source:
        (folder / "source.pdf").write_bytes(source)


def theme_of(lesson_id: int) -> dict[str, Any]:
    return load(lesson_id)[0]


def load(lesson_id: int) -> tuple[dict[str, Any], bytes]:
    folder = lesson_dir(lesson_id)
    if not (folder / "theme.json").exists():  # lessons made before decks were kept
        lesson = db.get("lessons", lesson_id) or {"title": ""}
        theme, background = house_theme(lesson["title"])
        save(lesson_id, theme, background, None)
    return json.loads((folder / "theme.json").read_text()), (folder / "background.png").read_bytes()


# ---------- drawing a slide in the deck's look ----------

def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r'<span class="k">\1</span>', text)
    text = re.sub(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])", r"<i>\1</i>", text)
    return text


def to_html(markdown: str) -> str:
    """The small subset of markdown the agents write: paragraphs, lists, code fences, tables."""
    out: list[str] = []
    lines = (markdown or "").replace("\r", "").split("\n")
    index, paragraph = 0, []

    def flush() -> None:
        if paragraph:
            out.append("<p>" + "<br>".join(_inline(line) for line in paragraph) + "</p>")
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("```"):
            flush()
            code = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code.append(lines[index])
                index += 1
            out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
        elif re.match(r"^\s*\|.*\|\s*$", line):
            flush()
            rows = []
            while index < len(lines) and re.match(r"^\s*\|.*\|\s*$", lines[index]):
                cells = [c.strip() for c in lines[index].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                index += 1
            body = "".join("<tr>" + "".join(f"<{'th' if r == 0 else 'td'}>{_inline(c)}</{'th' if r == 0 else 'td'}>" for c in cells) + "</tr>" for r, cells in enumerate(rows))
            out.append(f"<table>{body}</table>")
            continue
        elif match := re.match(r"^(\s*)([-*•]|\d+[.)])\s+(.*)$", line):
            flush()
            deep = len(match.group(1)) >= 2
            mark = "•" if not match.group(2)[0].isdigit() else match.group(2)
            out.append(f'<p class="{"li2" if deep else "li"}"><span class="dot">{mark}</span>&nbsp;{_inline(match.group(3))}</p>')
        elif not line.strip():
            flush()
        else:
            paragraph.append(re.sub(r"^#{1,6}\s+", "", line.strip()))
        index += 1
    flush()
    return "".join(out)


def _rgb(color: str) -> tuple[float, float, float]:
    value = int(color.lstrip("#"), 16)
    return (value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255


def _css(theme: dict[str, Any], size: float) -> str:
    family = "serif" if theme.get("serif") else "sans-serif"
    keyword = f"color:{theme['accent']};" + ("font-weight:bold;" if theme.get("keyword_bold") else "")
    return (
        f"body{{font-family:{family};font-size:{size}pt;color:{theme['text']};line-height:1.28;}}"
        "p{margin:0 0 0.55em 0;}"
        ".li{margin:0 0 0.5em 0;padding-left:1.15em;text-indent:-1.15em;}"
        ".li2{margin:0 0 0.4em 1.3em;padding-left:1.1em;text-indent:-1.1em;font-size:0.92em;}"
        f".dot{{color:{theme['accent']};font-weight:bold;font-size:1.25em;}}"
        f".k{{{keyword}}}"
        "code{font-family:monospace;font-size:0.95em;}"
        "pre{font-family:monospace;font-size:0.86em;background-color:#f1f1f1;padding:0.55em 0.7em;margin:0.1em 0 0.7em 0;line-height:1.22;}"
        "table{border-collapse:collapse;margin:0 0 0.6em 0;}"
        f"td,th{{border:0.6pt solid #555;padding:0.25em 0.7em;font-size:0.92em;}}th{{color:{theme['accent']};}}"
    )


def _steps_height(theme: dict[str, Any], steps: list[dict[str, Any]]) -> float:
    return len(steps) * theme["body_size"] * 4.1


def _draw_steps(page: pymupdf.Page, theme: dict[str, Any], steps: list[dict[str, Any]], top: float, bottom: float) -> None:
    """Rows of boxed cells with arrows pointing at them: how lecture decks show a list changing."""
    unit = theme["body_size"]
    row = min(unit * 4.1, (bottom - top) / max(1, len(steps)))
    scale = row / (unit * 4.1)
    cell_h, font = unit * 1.55 * scale, unit * 0.86 * scale
    ink, alert = _rgb(theme["text"]), _rgb(theme["alert"])
    usable = theme["width"] - 2 * theme["margin"]
    for number, step in enumerate(steps):
        cells = ["" if str(c).strip() in ("-", "_", "–", "empty") else str(c) for c in step.get("cells", [])][:10]
        caption = str(step.get("caption", "")).strip()
        y = top + number * row + unit * 1.25 * scale
        widths = [max(cell_h * 1.25, pymupdf.get_text_length(c, "hebo", font) + font * 1.1) for c in cells] or [cell_h * 3]
        total = sum(widths)
        squeeze = min(1.0, usable * 0.62 / total)
        widths = [w * squeeze for w in widths]
        total = sum(widths)
        x = theme["margin"] + (usable * 0.62 - total) / 2
        start = x
        edges = []
        for text, w in zip(cells or [""], widths):
            box = pymupdf.Rect(x, y, x + w, y + cell_h)
            page.draw_rect(box, color=ink, width=0.6 * scale, fill=(1, 1, 1))
            size = font * min(1.0, (w - 2) / max(1.0, pymupdf.get_text_length(text, "hebo", font)))
            page.insert_text((x + (w - pymupdf.get_text_length(text, "hebo", size)) / 2, y + cell_h / 2 + size * 0.36), text, fontsize=size, fontname="hebo", color=ink)
            edges.append((x, x + w))
            x += w
        if not cells:
            page.insert_text((start + widths[0] / 2 - pymupdf.get_text_length("empty", "heit", font) / 2, y + cell_h / 2 + font * 0.36), "empty", fontsize=font, fontname="heit", color=(0.5, 0.5, 0.5))
        taken: dict[int, int] = {}
        placed: list[tuple[float, float, int]] = []  # labels already drawn: left, right, level
        for pointer in step.get("pointers", [])[:4]:
            position = pointer.get("index")
            if not isinstance(position, int) or not 0 <= position < len(edges):
                continue
            label = str(pointer.get("label", ""))[:22]
            stack = taken.get(position, 0)
            taken[position] = stack + 1
            centre = (edges[position][0] + edges[position][1]) / 2 + stack * font * 0.9
            small = font * 0.82
            tip = y - 1.2 * scale
            page.draw_line((centre, tip - unit * 0.55 * scale), (centre, tip), color=alert, width=0.7 * scale)
            page.draw_polyline([(centre - 2.2 * scale, tip - 3.4 * scale), (centre, tip), (centre + 2.2 * scale, tip - 3.4 * scale)], color=alert, width=0.7 * scale)
            half = pymupdf.get_text_length(label, "cobo", small) / 2
            level = 0
            while any(lv == level and centre - half < right + 2 and centre + half > left - 2 for left, right, lv in placed):
                level += 1
            placed.append((centre - half, centre + half, level))
            if level:
                page.draw_line((centre, tip - unit * 0.55 * scale - level * small), (centre, tip - unit * 0.55 * scale), color=alert, width=0.7 * scale)
            page.insert_text((centre - half, tip - unit * 0.68 * scale - level * small), label, fontsize=small, fontname="cobo", color=alert)
        if caption:
            box = pymupdf.Rect(start + total + unit * 0.9, y - unit * 0.5 * scale, theme["width"] - theme["margin"] * 0.6, y + cell_h + unit * 0.9 * scale)
            page.insert_htmlbox(box, f'<p>{_inline(caption)}</p>', css=_css(theme, unit * 0.9 * max(scale, 0.8)) + "p{margin:0;}")


def clean_steps(steps: Any) -> list[dict[str, Any]]:
    out = []
    for step in steps if isinstance(steps, list) else []:
        cells = [str(c).strip()[:12] for c in (step.get("cells") or [])][:10]
        if not any(cells):
            cells = []
        pointers = [{"label": str(p.get("label", "")).strip()[:14], "index": p.get("index")} for p in (step.get("pointers") or []) if isinstance(p, dict) and isinstance(p.get("index"), int)]
        merged: dict[int, str] = {}  # two labels on one cell read better as one: "front, rear"
        for pointer in pointers:
            merged[pointer["index"]] = f"{merged[pointer['index']]}, {pointer['label']}"[:22] if pointer["index"] in merged else pointer["label"]
        pointers = [{"label": label, "index": index} for index, label in merged.items()]
        if cells or step.get("caption"):
            out.append({"caption": str(step.get("caption", "")).strip()[:90], "cells": cells, "pointers": pointers})
    return out[:4]


def draw(theme: dict[str, Any], background: bytes, title: str, body: str, steps: list[dict[str, Any]] | None = None, number: str = "") -> pymupdf.Document:
    """One slide, as a one-page PDF, in the deck's look."""
    steps = clean_steps(steps)
    doc = pymupdf.open()
    width, height = theme["width"], theme["height"]
    page = doc.new_page(width=width, height=height)
    page.insert_image(page.rect, stream=background)
    head = theme["title"]
    pad = head["size"] * 0.22
    right = width - (head["x"] if head["align"] == "left" else head["x"])
    box = pymupdf.Rect(head["x"], head["y0"] - pad, max(right, head["x"] + 50), head["y0"] + head["size"] * 1.32)
    style = f"font-family:{'serif' if theme.get('serif') else 'sans-serif'};font-size:{head['size']}pt;color:{head['color']};text-align:{head['align']};margin:0;line-height:1.1;" + ("font-weight:bold;" if head.get("bold") else "")
    page.insert_htmlbox(box, f'<p style="{style}">{_inline(title or "")}</p>')
    top, bottom = theme["content_top"], theme["content_bottom"]
    content = to_html(body)
    reserve = min(_steps_height(theme, steps), (bottom - top) * (0.72 if content else 1.0)) if steps else 0
    text_bottom = bottom - reserve
    used = 0.0
    if content:
        area = pymupdf.Rect(theme["margin"], top, width - theme["margin"], text_bottom)
        spare, _ = page.insert_htmlbox(area, content, css=_css(theme, theme["body_size"]))
        used = area.height - max(spare, 0)
    if steps:
        start = top + used + (theme["body_size"] * 0.4 if content else 0)
        _draw_steps(page, theme, steps, start, bottom)
    spot = theme.get("number")
    if spot and number:
        size = spot["size"]
        length = pymupdf.get_text_length(number, "helv", size)
        x = spot["x1"] - length if spot.get("right", True) else spot["x0"]
        page.insert_text((x, spot["y1"] - size * 0.24), number, fontsize=size, fontname="helv", color=_rgb(spot["color"]))
    return doc


# ---------- images and exports ----------

def numbered(lesson_id: int, slides: list[dict[str, Any]], slide: dict[str, Any]) -> dict[str, Any]:
    """The slide with the page number to print on it.

    Once a slide has been added, every page is renumbered (6 / 26), the teacher's own pages included,
    so the deck counts straight through. An untouched deck keeps its pages exactly as uploaded.
    """
    theme, _ = load(lesson_id)
    spot = theme.get("number")
    if not spot:
        return {**slide, "number": ""}
    draft = slide.get("position") is None
    changed = draft or any(s.get("origin") == "agent" for s in slides)
    if not changed and not theme.get("house"):
        return {**slide, "number": ""}
    total = len(slides) + (1 if draft else 0)
    position = slide.get("position") or slide.get("before") or total
    return {**slide, "number": f"{position} / {total}" if spot.get("of") else str(position)}


def page_label(lesson_id: int, position: int, total: int) -> str:
    spot = theme_of(lesson_id).get("number")
    if not spot:
        return ""
    return f"{position} / {total}" if spot.get("of") else str(position)


def _renumber(page: pymupdf.Page, theme: dict[str, Any], label: str) -> None:
    """Replace the page number printed on one of the teacher's own pages."""
    spot = theme.get("number")
    found = [s for s in _spans(page) if s["box"][1] > page.rect.height * 0.86 and PAGE_NUMBER.match(s["text"])]
    if not spot or not found:
        return
    old = max(found, key=lambda s: s["box"][0])
    box = pymupdf.Rect(old["box"])
    size, color = old["size"], _rgb(_hex(old["color"]))
    # the colour behind the number: sample a thin strip just left of it
    strip = pymupdf.Rect(max(0, box.x0 - 6), box.y0, max(1, box.x0 - 1), box.y1) & page.rect
    pix = page.get_pixmap(clip=strip, matrix=pymupdf.Matrix(3, 3), alpha=False)
    pixels = Counter(pix.samples[i : i + 3] for i in range(0, len(pix.samples), 3))
    back = tuple(v / 255 for v in pixels.most_common(1)[0][0]) if pixels else (1, 1, 1)
    length = pymupdf.get_text_length(label, "helv", size)
    right = spot.get("right", True)
    x = box.x1 - length if right else box.x0
    cover = pymupdf.Rect(min(box.x0, x) - 1, box.y0 - 0.5, max(box.x1, x + length) + 1, box.y1 + 0.5)
    page.add_redact_annot(cover, fill=back)
    page.apply_redactions(images=0, graphics=0)
    page.insert_text((x, box.y1 - size * 0.24), label, fontsize=size, fontname="helv", color=color)


def slide_document(lesson_id: int, slide: dict[str, Any], total: int | None = None) -> pymupdf.Document:
    """A one-page PDF for any slide: its own page from the uploaded deck, or drawn in the deck's look."""
    source = lesson_dir(lesson_id) / "source.pdf"
    if slide.get("page") is not None and slide.get("origin", "original") == "original" and source.exists():
        deck = pymupdf.open(source)
        if slide["page"] < len(deck):
            out = pymupdf.open()
            out.insert_pdf(deck, from_page=slide["page"], to_page=slide["page"])
            if slide.get("number"):
                _renumber(out[0], theme_of(lesson_id), slide["number"])
            return out
    theme, background = load(lesson_id)
    return draw(theme, background, slide.get("title") or "", slide.get("body") or "", (slide.get("extra") or {}).get("steps"), slide.get("number") or "")


def slide_png(lesson_id: int, slide: dict[str, Any], total: int | None = None, width: int = 1280) -> bytes:
    key = hashlib.sha256(json.dumps([VERSION, slide.get("page"), slide.get("origin"), slide.get("title"), slide.get("body"), slide.get("extra"), slide.get("number"), width], sort_keys=True, default=str).encode()).hexdigest()[:24]
    cache = lesson_dir(lesson_id) / "cache"
    cache.mkdir(exist_ok=True)
    target = cache / f"{key}.png"
    if target.exists():
        return target.read_bytes()
    doc = slide_document(lesson_id, slide, total)
    zoom = _zoom(doc[0].rect, width)
    data = doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    target.write_bytes(data)
    return data


def export_pdf(lesson_id: int, slides: list[dict[str, Any]]) -> bytes:
    """The whole deck: original pages untouched, added slides in place."""
    out = pymupdf.open()
    for slide in slides:
        out.insert_pdf(slide_document(lesson_id, slide, len(slides)))
    return out.tobytes(deflate=True, garbage=3)


def export_pptx(lesson_id: int, slides: list[dict[str, Any]]) -> bytes:
    """The same deck for PowerPoint: every slide as a full-page picture, text kept in the notes."""
    from pptx import Presentation
    from pptx.util import Emu

    theme, _ = load(lesson_id)
    deck = Presentation()
    deck.slide_width = Emu(int(12192000))
    deck.slide_height = Emu(int(12192000 * theme["height"] / theme["width"]))
    for slide in slides:
        page = deck.slides.add_slide(deck.slide_layouts[6])
        page.shapes.add_picture(io.BytesIO(slide_png(lesson_id, slide, len(slides), 2000)), 0, 0, width=deck.slide_width, height=deck.slide_height)
        page.notes_slide.notes_text_frame.text = f"{slide.get('title') or ''}\n\n{slide.get('body') or ''}" + ("\n\n(Added by Loopwise after the quiz.)" if slide.get("origin") == "agent" else "")
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()
