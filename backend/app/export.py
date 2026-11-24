"""Export the lesson deck, including slides the agents added, as a PowerPoint file."""
from __future__ import annotations

import io
import re
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

INK = RGBColor(0x18, 0x2B, 0x54)
MARKER = RGBColor(0xFF, 0xD8, 0x4A)


def _plain(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)\*", r"\1", text)
    return text.replace("`", "")


def deck_pptx(lesson: dict[str, Any], slides: list[dict[str, Any]]) -> bytes:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    blank = deck.slide_layouts[6]
    for slide in slides:
        page = deck.slides.add_slide(blank)
        added = slide.get("origin") == "agent"
        if added:  # a yellow strip marks slides written by the assistant and approved by the teacher
            strip = page.shapes.add_shape(1, 0, 0, Inches(0.25), deck.slide_height)
            strip.fill.solid()
            strip.fill.fore_color.rgb = MARKER
            strip.line.fill.background()
        title = page.shapes.add_textbox(Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.1)).text_frame
        title.word_wrap = True
        run = title.paragraphs[0].add_run()
        run.text = slide["title"] or ""
        run.font.size, run.font.bold, run.font.color.rgb = Pt(36), True, INK
        body = page.shapes.add_textbox(Inches(0.8), Inches(1.7), Inches(11.7), Inches(5.2)).text_frame
        body.word_wrap = True
        code, first = False, True
        for line in (slide["body"] or "").split("\n"):
            if line.strip().startswith("```"):
                code = not code
                continue
            if not line.strip() and not code:
                continue
            paragraph = body.paragraphs[0] if first else body.add_paragraph()
            first = False
            bullet = re.match(r"^\s*[-*] (.*)", line) if not code else None
            run = paragraph.add_run()
            run.text = line if code else ("• " + _plain(bullet.group(1)) if bullet else _plain(line))
            run.font.size = Pt(18 if code else 22)
            run.font.color.rgb = INK
            if code:
                run.font.name = "Courier New"
            paragraph.space_after = Pt(2 if code else 10)
        if added:
            page.notes_slide.notes_text_frame.text = f"Added by Loopwise in round {slide.get('added_round')} after the quiz, approved by the teacher."
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()
