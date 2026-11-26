"""Content Generator agent: writes the fix. Slides, student help with practice, follow-up quizzes."""
from __future__ import annotations

import json
import math
import random
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .. import db, deck, llm
from .common import APPROACHES, LETTERS, STYLE, active_count, deck_text, lesson_slides, memory_notes, normalise_questions

NAME = "Content Generator"

MCQ = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "correct_index": {"type": "integer"},
        "trap_index": {"type": "integer"},
        "explanation": {"type": "string"},
    },
}
STEP = {
    "type": "object",
    "properties": {
        "caption": {"type": "string"},
        "cells": {"type": "array", "items": {"type": "string"}},
        "pointers": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "index": {"type": "integer"}}}},
    },
}
SLIDE = {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}, "steps": {"type": "array", "items": STEP}}}

SLIDE_RULES = """Slide rules. The slide is drawn in the look of the teacher's own deck, so write it the way the slides around it are written.
- title: at most 7 words.
- body (markdown): at most 3 short bullets, 45 words in total. One idea per bullet. Mark the one or two key terms with **bold**. Reuse the names, numbers and code style of the slides around it.
  A short fenced code block (at most 5 lines) may replace a bullet when the lesson is about code.
- steps: a picture of a row of boxes changing, used instead of describing it in words. Use it whenever the idea is about a sequence
  (an array, list, queue, stack, string, a row of values) at successive moments. At most 3 steps, at most 8 cells each.
  cells: the values in order. pointers: labels that point at a cell by 0-based index (for example front, rear, i, top).
  caption: at most 9 words saying what just happened. Work each step out: its cells are the real contents at that moment
  (an item that was removed is gone from the cells; use "" for an empty slot). Leave steps empty when the idea is not about a sequence."""
HELP = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "explanation": {"type": "string"},
        "practice": {"type": "array", "items": MCQ},
    },
}

QUESTION_RULES = """Question rules (multiple choice, exactly 4 options, one correct):
- correct_index and trap_index are 0-based positions in options.
- trap_index is the option a student who still holds this misconception would pick. It must be wrong, and it must be the answer the wrong belief leads to.
- Test the misconception directly with a NEW situation: different numbers, names and context from the original quiz and from each other.
- explanation: one or two sentences on why the correct option is right and why the trap is tempting.
- Double-check every answer by working it out before you write correct_index."""

SYSTEM = f"""You are the Content Generator agent of a teaching assistant. A quiz revealed a misconception and the Curriculum Analyst found the gap in the slides.
Write the fix. A teacher will review everything before students see it.

What to write:
- approach: pick the teaching approach most likely to work, using the class history. Never pick one listed as already tried.
- approach_reason: at most 14 words, why this approach for this class. Name approaches in plain words ("a step-by-step trace"), never by their key.
- slide: a new slide for the lesson that closes the gap for future classes: the idea stated plainly plus one small example. See the slide rules.
- help: a note for the students who made this mistake, addressed to "you", using the chosen approach. headline: at most 9 words, names the idea without blame.
  explanation (markdown): at most 150 words. Start from what they likely thought, show why it breaks, give the right way to think. Never just restate the rule.
  practice: exactly 3 questions, easy to harder.
- followup: questions for the follow-up quiz that checks whether the fix worked.

{SLIDE_RULES}
{QUESTION_RULES}
{STYLE}"""


def _approach_menu(tried: list[str]) -> str:
    return "\n".join(f"- {key}: {text}{'  (ALREADY TRIED, did not work well enough)' if key in tried else ''}" for key, text in APPROACHES.items())


def _shuffle(question: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """Shuffle options so the right answer isn't always first; keep the indexes pointing at the same options."""
    options = list(question.get("options") or [])
    if len(options) < 2:
        return question
    correct = question.get("correct_index", 0)
    correct = correct if isinstance(correct, int) and 0 <= correct < len(options) else 0
    trap = question.get("trap_index")
    order = list(range(len(options)))
    rng.shuffle(order)
    out = {**question, "options": [options[i] for i in order], "correct_index": order.index(correct)}
    if isinstance(trap, int) and 0 <= trap < len(options) and trap != correct:
        out["trap_index"] = order.index(trap)
    else:
        out.pop("trap_index", None)
    return out


def _context(lesson: dict[str, Any], quiz: dict[str, Any], mis: dict[str, Any], slides: list[dict]) -> str:
    by_qid = {q["id"]: q for q in quiz["questions"]}
    evidence = []
    for signal in mis["signals"]:
        question = by_qid.get(signal["question_id"])
        if not question:
            continue
        wrong = f"{LETTERS[signal['option']]}. {question['options'][signal['option']]}" if "option" in signal else f"{signal.get('text', '')}. Example answer: {' '.join(str(signal.get('example', '')).split())[:500]}"
        right = question["options"][question["correct_index"]] if question["type"] == "mcq" else str(question.get("answer", ""))[:900]
        evidence.append(f"- Original quiz question: {question['prompt']}\n  They answered: {wrong}\n  Correct: {right}")
    analysis = mis.get("analysis") or {}
    return (
        f"LESSON: {lesson['title']}\n\nSLIDES:\n{deck_text(slides, 900)}\n\n=====\n"
        f"MISCONCEPTION: {mis['label']}\n{mis['description']}\n\nEVIDENCE:\n" + "\n".join(evidence) + "\n\n"
        f"ANALYST FINDING ({analysis.get('gap', '')}): {analysis.get('finding', '')}\n"
        f"What the fix must make clear: {analysis.get('fix_direction', '')}\n"
        f"The new slide goes before slide {analysis.get('insert_before', len(slides) + 1)}.\n"
    )


def _write_fix(lesson: dict[str, Any], quiz: dict[str, Any], mis: dict[str, Any], n_followup: int, with_slide: bool) -> dict[str, Any]:
    slides = lesson_slides(lesson["id"])
    history = mis.get("history") or []
    tried = [h["approach"] for h in history if h.get("approach")]
    properties: dict[str, Any] = {
        "approach": {"type": "string", "enum": [k for k in APPROACHES if k not in tried] or list(APPROACHES)},
        "approach_reason": {"type": "string"},
    }
    if with_slide:
        properties["slide"] = SLIDE
    properties["help"] = HELP
    properties["followup"] = {"type": "array", "items": MCQ}
    past = ""
    if history:
        past = "EARLIER ROUNDS FOR THIS MISCONCEPTION:\n" + "\n".join(
            f"- Round {h['round']}: approach {h['approach']}, understanding went {round(h['before'] * 100)}% -> {round(h['after'] * 100)}%. Not enough." for h in history
        )
        past += "\nThe students you are writing for already read the earlier help and still got it wrong. Take a clearly different route.\n\n"
    course = db.get("lessons", lesson["id"])["course_id"]
    user = (
        _context(lesson, quiz, mis, slides)
        + f"\n{past}APPROACHES:\n{_approach_menu(tried)}\n\nCLASS HISTORY (what worked before in this class):\n{memory_notes(course)}\n\n"
        + f"Write exactly {n_followup} followup questions"
        + ("." if with_slide else ". Do not write a slide this time.")
    )
    fix = llm.ask_json(SYSTEM, user, {"type": "object", "properties": properties}, name="fix", max_tokens=9000)
    rng = random.Random(mis["id"] * 100 + lesson["round"])
    fix["help"]["practice"] = [_shuffle(q, rng) for q in fix["help"].get("practice", [])][:3]
    fix["followup"] = [_shuffle(q, rng) for q in fix.get("followup", [])][:n_followup]
    return fix


def build_round(lesson: dict[str, Any], quiz: dict[str, Any], misconception_ids: list[int], order: dict[str, Any] | None = None) -> None:
    """Write this round's proposals for every open misconception. Round 1 includes slides; later rounds are help + quiz."""
    lesson_id, round_no = lesson["id"], lesson["round"]
    first = round_no == 1
    misconceptions = [db.get("misconceptions", i) for i in misconception_ids]
    per = min(5, max(2, math.ceil(5 / max(1, len(misconceptions)))))
    db.log(
        lesson_id,
        NAME,
        f"Writing fixes for {len(misconceptions)} misconception{'s' if len(misconceptions) != 1 else ''}",
        ("A new slide, student help with practice, and follow-up questions for each." if first else "New help with a different approach, and a new follow-up quiz for the students still struggling."),
        kind="thinking",
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        fixes = list(pool.map(lambda m: _write_fix(lesson, quiz, m, per, first), misconceptions))

    slides = lesson_slides(lesson_id)
    followup: list[dict[str, Any]] = []
    for mis, fix in zip(misconceptions, fixes):
        analysis = mis.get("analysis") or {}
        approach = fix["approach"]
        if first and fix.get("slide"):
            before = analysis.get("insert_before", len(slides) + 1)
            anchor = next((s["id"] for s in slides if s["position"] == before), None)
            db.insert(
                "proposals", lesson_id=lesson_id, round=round_no, misconception_id=mis["id"], kind="slide",
                title=fix["slide"]["title"],
                payload_json={"title": fix["slide"]["title"], "body": fix["slide"]["body"], "steps": deck.clean_steps(fix["slide"].get("steps")), "insert_before": before, "anchor_slide_id": anchor},
                created=db.now(),
            )
        db.insert(
            "proposals", lesson_id=lesson_id, round=round_no, misconception_id=mis["id"], kind="help",
            title=fix["help"]["headline"],
            payload_json={
                "approach": approach, "approach_reason": fix.get("approach_reason", ""), "headline": fix["help"]["headline"],
                "explanation": fix["help"]["explanation"], "practice": fix["help"]["practice"],
            },
            created=db.now(),
        )
        for question in fix["followup"]:
            followup.append({**question, "target": mis["id"]})
        db.log(
            lesson_id,
            NAME,
            f"Drafted the fix for “{mis['label']}”",
            f"Approach: {approach.replace('_', ' ')}. {fix.get('approach_reason', '')} Help goes to {active_count(mis['id'])} students.",
            data={"misconception_id": mis["id"]},
        )

    random.Random(lesson_id * 31 + round_no).shuffle(followup)
    questions = normalise_questions([{**q, "id": f"f{round_no}_{i}"} for i, q in enumerate(followup, start=1)])
    db.insert(
        "proposals", lesson_id=lesson_id, round=round_no, misconception_id=None, kind="followup_quiz",
        title=f"Follow-up quiz, round {round_no}",
        payload_json={"title": f"{lesson['title']}: follow-up {round_no}", "questions": questions, "audience": "class" if first else "struggling"},
        created=db.now(),
    )
    if first and order and order.get("order"):
        db.insert(
            "proposals", lesson_id=lesson_id, round=round_no, misconception_id=None, kind="reorder",
            title="Reordered lesson plan",
            payload_json={"order": [next(s["id"] for s in slides if s["position"] == p) for p in order["order"]], "reason": order.get("order_reason", "")},
            created=db.now(),
        )
    count = db.one("SELECT COUNT(*) AS n FROM proposals WHERE lesson_id = ? AND round = ? AND status = 'pending'", (lesson_id, round_no))["n"]
    db.log(lesson_id, NAME, f"{count} items ready for the teacher", "Nothing reaches students until the teacher approves it.", kind="handoff")


REVISE_SYSTEM = f"""You are the Content Generator agent of a teaching assistant. The teacher sent one of your drafts back with a note.
Rewrite the draft so it does what the note asks. Keep what the note does not mention. Keep the same number of questions.

{SLIDE_RULES}
{QUESTION_RULES}
{STYLE}"""


def revise(proposal: dict[str, Any], note: str) -> None:
    """Rewrite a proposal the teacher sent back."""
    lesson = db.get("lessons", proposal["lesson_id"])
    payload = proposal["payload"]
    mis = db.get("misconceptions", proposal["misconception_id"]) if proposal["misconception_id"] else None
    about = f"MISCONCEPTION: {mis['label']}\n{mis['description']}\n\n" if mis else ""
    rng = random.Random(proposal["id"] * 7 + proposal["revision"])
    if proposal["kind"] == "slide":
        result = llm.ask_json(REVISE_SYSTEM, f"LESSON: {lesson['title']}\n{about}CURRENT SLIDE\nTitle: {payload['title']}\n{payload['body']}\nSteps: {json.dumps(payload.get('steps') or [])}\n\nTEACHER'S NOTE: {note}", SLIDE, name="slide")
        payload = {**payload, "title": result["title"], "body": result["body"], "steps": deck.clean_steps(result.get("steps"))}
        title = result["title"]
    elif proposal["kind"] == "help":
        current = f"Headline: {payload['headline']}\n{payload['explanation']}\n\nPractice:\n" + "\n".join(
            f"{i}. {q['prompt']} | options: {q['options']} | correct: {q['correct_index']}" for i, q in enumerate(payload["practice"], start=1)
        )
        result = llm.ask_json(REVISE_SYSTEM, f"LESSON: {lesson['title']}\n{about}CURRENT STUDENT HELP (approach: {payload['approach']})\n{current}\n\nTEACHER'S NOTE: {note}", HELP, name="help", max_tokens=6000)
        payload = {**payload, "headline": result["headline"], "explanation": result["explanation"], "practice": [_shuffle(q, rng) for q in result["practice"]][:3]}
        title = result["headline"]
    elif proposal["kind"] == "followup_quiz":
        labels = {m["id"]: m for m in db.q("SELECT * FROM misconceptions WHERE lesson_id = ?", (lesson["id"],))}
        current = "\n".join(
            f"{i}. [checks misconception {q.get('target')}: {labels.get(q.get('target'), {}).get('label', '')}] {q['prompt']} | options: {q['options']} | correct: {q['correct_index']} | trap: {q.get('trap_index')}"
            for i, q in enumerate(payload["questions"], start=1)
        )
        item = {**MCQ, "properties": {"target": {"type": "integer"}, **MCQ["properties"]}}
        result = llm.ask_json(
            REVISE_SYSTEM + "\nEach question keeps the `target` misconception number it checks.",
            f"LESSON: {lesson['title']}\nCURRENT FOLLOW-UP QUIZ\n{current}\n\nTEACHER'S NOTE: {note}",
            {"type": "object", "properties": {"questions": {"type": "array", "items": item}}},
            name="quiz",
            max_tokens=7000,
        )
        valid = {q.get("target") for q in payload["questions"]}
        fresh = [_shuffle(q, rng) for q in result["questions"] if q.get("target") in valid]
        if len(fresh) >= max(1, len(payload["questions"]) - 1):
            payload = {**payload, "questions": normalise_questions([{**q, "id": f"f{proposal['round']}_{i}r{proposal['revision']}"} for i, q in enumerate(fresh, start=1)])}
        title = proposal["title"]
    else:
        return
    db.update("proposals", proposal["id"], payload_json=payload, title=title, status="pending", revision=proposal["revision"] + 1, edited=0)
    db.log(lesson["id"], NAME, f"Rewrote “{title}” from the teacher's note", f"Note: {note}", data={"proposal_id": proposal["id"]})


# --- quizzes for the teacher: write one from the material, or read one from any text ---

QUIZ_ITEM = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["mcq", "short", "code"]},
        "prompt": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "correct_index": {"type": "integer"},
        "answer": {"type": "string"},
        "topic": {"type": "string"},
        "explanation": {"type": "string"},
    },
}
QUIZ_SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}, "questions": {"type": "array", "items": QUIZ_ITEM}}}


def write_quiz(lesson: dict[str, Any], count: int) -> dict[str, Any]:
    slides = lesson_slides(lesson["id"])
    result = llm.ask_json(
        f"""You write a diagnostic quiz from lesson slides. Exactly {count} questions.
Most are multiple choice (type mcq): 4 options, one correct. The quiz must reveal WHY a student is wrong: every wrong option is the answer a specific, common wrong belief leads to. No joke options, no "all of the above".
About one question in four is a written one (type short): the student works something out and writes the result (an output, a value, the state after some steps). Empty `options`; `answer` holds the exact expected result.
Cover the lesson's main ideas, in the order taught. Ask students to apply ideas (predict, compute, pick the right case), not recall wording.
correct_index is 0-based; vary its position. For mcq leave `answer` empty. topic: 1 to 3 words. explanation: one sentence.
Work out each answer before writing correct_index.
{STYLE}""",
        f"LESSON: {lesson['title']}\n\n{deck_text(slides, 1200)}",
        QUIZ_SCHEMA,
        name="quiz",
        max_tokens=9000,
    )
    return {"title": result.get("title") or f"{lesson['title']} quiz", "questions": normalise_questions(result.get("questions", []))}


def read_quiz(text: str, limit: int = 12) -> dict[str, Any]:
    """Turn a pasted or uploaded quiz or assignment in any layout into structured questions."""
    result = llm.ask_json(
        f"""You convert a teacher's quiz, exam or assignment sheet, in whatever layout it was written, into structured questions.
Keep the teacher's wording. Drop page furniture (university name, name and ID fields, marks tables, page numbers, "to be solved in tutorial").
In `prompt` use markdown: fenced code blocks for code, class listings and sample input/output.
- type mcq (multiple choice, true/false): put the choices in `options` (without their letters) and set correct_index (0-based) from the answer key or marking.
  If no answer is marked, work the answer out yourself.
- type short (a value, an output, a sentence, a trace): empty `options`, and the model answer in `answer` (from the key, or your own if missing).
- type code (write a method, a class, a program): empty `options`, and in `answer` a correct, compact solution in the language the sheet uses
  (from the key if the sheet has one, otherwise write it and check it against the sheet's examples). The prompt must keep every requirement and the given class or method signatures.
- An exercise with separate parts becomes separate questions. If the sheet has more than {limit} questions, keep the first {limit}.
- topic: 1 to 3 words. explanation: empty unless the source gives one.
{STYLE}""",
        text[:30000],
        QUIZ_SCHEMA,
        name="quiz",
        max_tokens=14000,
    )
    return {"title": result.get("title") or "Quiz", "questions": normalise_questions(result.get("questions", [])[:limit])}
