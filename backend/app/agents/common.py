"""Shared pieces: question shape, prompts' common rules, small lookups."""
from __future__ import annotations

import re
from typing import Any

from .. import db

LETTERS = "ABCDEFGH"

STYLE = (
    "Write in the same language as the lesson material (if the material is Arabic, write Arabic). "
    "Be concrete and brief. Plain words a student of this course would use. Titles and headlines in sentence case. "
    "Markdown is allowed in fields that say so: short paragraphs, lists, and fenced code blocks for code. No headings."
)

APPROACHES = {
    "rule_example": "State the rule plainly in one sentence, then one minimal example that shows it.",
    "worked_trace": "A step-by-step worked example: trace every step and show the value at each step.",
    "analogy": "An everyday analogy first, then map it back to the real thing.",
    "contrast": "Two near-identical cases side by side, one right and one wrong, and say exactly what differs.",
    "find_the_bug": "Show the mistake as a 'find the bug' case: the wrong reasoning, where it breaks, the repair.",
}


def normalise_questions(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Clean questions from the model, an import or the editor into the stored shape."""
    out = []
    for index, item in enumerate(raw, start=1):
        prompt = str(item.get("prompt", "")).strip()
        if not prompt:
            continue
        options = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
        kind = "mcq" if len(options) >= 2 else "code" if item.get("type") == "code" else "short"
        question: dict[str, Any] = {
            "id": str(item.get("id") or f"q{index}"),
            "type": kind,
            "prompt": prompt,
            "topic": str(item.get("topic", "")).strip(),
            "explanation": str(item.get("explanation", "")).strip(),
        }
        if kind == "mcq":
            correct = item.get("correct_index", 0)
            correct = correct if isinstance(correct, int) and 0 <= correct < len(options) else 0
            question.update(options=options, correct_index=correct)
        else:
            question.update(options=[], answer=str(item.get("answer", "")).strip())
        if item.get("source") in ("quiz", "assignment"):
            question["source"] = item["source"]
        for extra in ("target", "trap_index"):
            if item.get(extra) is not None:
                question[extra] = item[extra]
        out.append(question)
    seen: set[str] = set()
    for index, question in enumerate(out, start=1):
        if question["id"] in seen:
            question["id"] = f"q{index}"
        seen.add(question["id"])
    return out


def norm_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip().lower()


def answer_label(question: dict[str, Any], answer: Any) -> str:
    """What a student answered, as text to show them."""
    if answer is None or answer == "":
        return "(left blank)"
    if question["type"] == "mcq" and isinstance(answer, int) and 0 <= answer < len(question["options"]):
        return f"{LETTERS[answer]}. {question['options'][answer]}"
    return str(answer)


def deck_text(slides: list[dict[str, Any]], limit: int = 1400) -> str:
    parts = []
    for slide in slides:
        body = slide["body"] or ""
        if len(body) > limit:
            body = body[:limit] + " …"
        tag = " (added by the assistant)" if slide.get("origin") == "agent" else ""
        parts.append(f"--- Slide {slide['position']}{tag}: {slide['title']}\n{body}")
    return "\n\n".join(parts)


def lesson_slides(lesson_id: int) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM slides WHERE lesson_id = ? ORDER BY position", (lesson_id,))


def class_size(lesson_id: int) -> int:
    """Students who sat the main quiz: the denominator for mastery."""
    row = db.one(
        "SELECT COUNT(*) AS n FROM submissions s JOIN quizzes z ON z.id = s.quiz_id WHERE z.lesson_id = ? AND z.kind = 'main'",
        (lesson_id,),
    )
    return row["n"] if row else 0


def active_count(misconception_id: int) -> int:
    row = db.one("SELECT COUNT(*) AS n FROM student_misconceptions WHERE misconception_id = ? AND status = 'active'", (misconception_id,))
    return row["n"] if row else 0


def mastery(lesson_id: int, misconception_id: int) -> float:
    """Share of the class that does not hold this misconception."""
    size = class_size(lesson_id)
    return 1.0 if size == 0 else round(1 - active_count(misconception_id) / size, 4)


def memory_notes(course_id: int, limit: int = 12) -> str:
    rows = db.q("SELECT * FROM memory WHERE course_id = ? AND kind = 'approach_result' ORDER BY id DESC LIMIT ?", (course_id, limit))
    if not rows:
        return "No history yet for this class."
    return "\n".join(f"- {row['content']}" for row in rows)
