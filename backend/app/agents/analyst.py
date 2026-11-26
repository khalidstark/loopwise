"""Curriculum Analyst agent: links each misconception to the slides that caused it."""
from __future__ import annotations

from typing import Any

from .. import db, ingest, llm
from .common import LETTERS, STYLE, deck_text, lesson_slides

NAME = "Curriculum Analyst"

GAPS = ["missing_explanation", "too_shallow", "missing_example", "bad_ordering", "ambiguous_wording", "not_in_material"]

SYSTEM = f"""You are the Curriculum Analyst agent of a teaching assistant. You get a lesson's slides and the misconceptions a quiz revealed.
For each misconception, find what in the material caused it or failed to prevent it.

Rules:
- Read the slides closely. Quote or point to the exact slide numbers. If the needed idea is never stated, say so (missing_explanation).
- gap: missing_explanation (never taught), too_shallow (mentioned, not explained), missing_example (rule given, never shown),
  bad_ordering (used before it is taught), ambiguous_wording (a sentence can be read the wrong way), not_in_material (material is fine).
- slide_positions: the slides involved (where the wrong idea starts, or where the missing idea should have been).
- finding: one sentence of at most 24 words a teacher can act on, naming slide numbers.
- insert_before: the slide number a new explanation slide should go in front of (use last slide number + 1 to append).
- fix_direction: one sentence on what the new slide must make clear.
- order: only if moving existing slides would help, give the full new order as slide numbers; otherwise an empty list.
{STYLE}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "analyses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "gap": {"type": "string", "enum": GAPS},
                    "slide_positions": {"type": "array", "items": {"type": "integer"}},
                    "finding": {"type": "string"},
                    "insert_before": {"type": "integer"},
                    "fix_direction": {"type": "string"},
                },
            },
        },
        "order": {"type": "array", "items": {"type": "integer"}},
        "order_reason": {"type": "string"},
    },
}


def analyse(lesson: dict[str, Any], quiz: dict[str, Any], misconception_ids: list[int]) -> dict[str, Any]:
    lesson_id = lesson["id"]
    slides = lesson_slides(lesson_id)
    by_qid = {q["id"]: q for q in quiz["questions"]}
    misconceptions = [db.get("misconceptions", i) for i in misconception_ids]

    use = slides
    blocks = []
    hits_all: set[int] = set()
    for mis in misconceptions:
        questions = " ".join(by_qid[s["question_id"]]["prompt"] for s in mis["signals"] if s["question_id"] in by_qid)
        hits = ingest.search(slides, f"{mis['label']} {mis['description']} {questions}", k=4)
        hits_all.update(h["position"] for h in hits)
        db.log(
            lesson_id,
            NAME,
            f"Searched the slides for “{mis['label']}”",
            "Closest slides: " + (", ".join(f"{h['position']} ({h['title']})" for h in hits) or "none match"),
            kind="tool",
        )
        evidence = []
        for signal in mis["signals"]:
            question = by_qid.get(signal["question_id"])
            if not question:
                continue
            wrong = f"{LETTERS[signal['option']]}. {question['options'][signal['option']]}" if "option" in signal else f"{signal.get('text', '')}. Example answer: {' '.join(str(signal.get('example', '')).split())[:500]}"
            right = question["options"][question["correct_index"]] if question["type"] == "mcq" else str(question.get("answer", ""))[:900]
            evidence.append(f"  - Question: {question['prompt']}\n    Students answered: {wrong}\n    Correct: {right}")
        blocks.append(f"Misconception key={mis['key']}: {mis['label']}\n{mis['description']}\nEvidence:\n" + "\n".join(evidence))
    if len(slides) > 45:  # long deck: read the search hits and their neighbours
        keep = {p + d for p in hits_all for d in (-1, 0, 1)}
        use = [s for s in slides if s["position"] in keep]

    db.log(lesson_id, NAME, f"Reading {len(use)} slides against {len(misconceptions)} misconceptions", "", kind="thinking")
    result = llm.ask_json(
        SYSTEM,
        f"LESSON: {lesson['title']}\nSlides are numbered 1 to {len(slides)}.\n\n{deck_text(use)}\n\n=====\n\n" + "\n\n".join(blocks),
        SCHEMA,
        name="curriculum_analysis",
    )
    by_key = {a["key"]: a for a in result.get("analyses", [])}
    last = len(slides)
    for mis in misconceptions:
        analysis = by_key.get(mis["key"]) or {"gap": "not_in_material", "slide_positions": [], "finding": "No link to the material was found.", "insert_before": last + 1, "fix_direction": mis["description"]}
        analysis["slide_positions"] = sorted({p for p in analysis.get("slide_positions", []) if 1 <= p <= last})
        analysis["insert_before"] = min(max(1, int(analysis.get("insert_before") or last + 1)), last + 1)
        analysis.pop("key", None)
        db.update("misconceptions", mis["id"], analysis_json=analysis)
        where = ", ".join(str(p) for p in analysis["slide_positions"]) or "—"
        db.log(
            lesson_id,
            NAME,
            f"Root cause for “{mis['label']}”: {analysis['gap'].replace('_', ' ')}",
            f"Slides {where}. {analysis['finding']}",
            kind="finding",
            data={"misconception_id": mis["id"]},
        )
    order = [p for p in result.get("order", []) if isinstance(p, int)]
    valid = sorted(order) == list(range(1, last + 1)) and order != list(range(1, last + 1))
    return {"order": order if valid else [], "order_reason": result.get("order_reason", "") if valid else ""}
