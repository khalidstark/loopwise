"""Orchestrator: receives events and decides which agent runs next.

Events: main_quiz_closed, proposals_settled, followup_closed, proposal_sent_back.
The loop: Observe (grade) -> Decide (diagnose, analyse) -> Act (write fixes, teacher approves, deliver)
-> Check (follow-up) -> Repeat with a new approach, or stop.
"""
from __future__ import annotations

import threading
import traceback
from typing import Any, Callable

from .. import db, llm
from . import analyst, generator, grader, tutor
from .common import active_count, class_size

NAME = "Orchestrator"
MAX_ROUNDS = 3
_locks: dict[int, threading.Lock] = {}
SYNC = False  # tests run handlers inline


def _run(lesson_id: int, busy: str, work: Callable[[], None]) -> None:
    lock = _locks.setdefault(lesson_id, threading.Lock())

    def task() -> None:
        with lock:
            db.update("lessons", lesson_id, busy=busy, error=None)
            try:
                work()
            except Exception as error:  # an agent failed: stop, tell the teacher, allow a retry
                traceback.print_exc()
                message = str(error) if isinstance(error, llm.LLMError) else f"{type(error).__name__}: {error}"
                db.update("lessons", lesson_id, error=message)
                db.log(lesson_id, NAME, "An agent stopped with an error", message, kind="error")
            finally:
                db.update("lessons", lesson_id, busy=None)

    if SYNC:
        task()
    else:
        db.update("lessons", lesson_id, busy=busy, error=None)
        threading.Thread(target=task, daemon=True).start()


def emit(lesson_id: int, event: str, **data: Any) -> None:
    handlers = {
        "main_quiz_closed": (_on_main_closed, "Diagnosing the quiz"),
        "proposals_settled": (_on_settled, "Delivering the approved fixes"),
        "followup_closed": (_on_followup_closed, "Checking whether the fix worked"),
        "proposal_sent_back": (_on_sent_back, "Rewriting from your note"),
    }
    handler, busy = handlers[event]
    _run(lesson_id, busy, lambda: handler(lesson_id, **data))


def _main_quiz(lesson_id: int) -> dict[str, Any]:
    return db.one("SELECT * FROM quizzes WHERE lesson_id = ? AND kind = 'main'", (lesson_id,))


# --- Observe + Decide + draft the Act ---

def _on_main_closed(lesson_id: int) -> None:
    lesson = db.get("lessons", lesson_id)
    quiz = _main_quiz(lesson_id)
    existing = db.q("SELECT id FROM misconceptions WHERE lesson_id = ?", (lesson_id,))
    if lesson["round"] == 0:
        db.update("lessons", lesson_id, stage="analysing", round=1)
        lesson = db.get("lessons", lesson_id)
        db.log(lesson_id, NAME, "Quiz closed. Starting the loop", "Event: quiz closed. Next: the Grader marks the answers and looks for shared mistakes.", kind="decision")
    if not existing:
        ids = grader.diagnose(lesson, quiz)
        if not ids:
            db.log(lesson_id, NAME, "Nothing to fix", "No shared misconception, so no fix is needed. Closing the loop.", kind="decision")
            _finish(lesson_id)
            return
    else:  # retry after an error: keep the diagnosis
        ids = [m["id"] for m in existing]
    db.log(lesson_id, NAME, f"{len(ids)} misconception{'s' if len(ids) != 1 else ''} to trace", "Next: the Curriculum Analyst finds what in the slides caused each one.", kind="decision")
    order = analyst.analyse(lesson, quiz, ids)
    db.log(lesson_id, NAME, "Causes found. Time to write the fixes", "Next: the Content Generator writes a slide, student help and a follow-up quiz.", kind="decision")
    db.run("DELETE FROM proposals WHERE lesson_id = ? AND round = ?", (lesson_id, lesson["round"]))
    generator.build_round(lesson, quiz, ids, order)
    db.update("lessons", lesson_id, stage="approval")
    db.log(lesson_id, NAME, "Waiting for the teacher", "Event needed: teacher approval. Nothing is sent until then.", kind="waiting")


def _on_sent_back(lesson_id: int, proposal_id: int, note: str) -> None:
    generator.revise(db.get("proposals", proposal_id), note)


# --- Act: apply what the teacher approved ---

def settle_if_ready(lesson_id: int) -> bool:
    """Called after every teacher decision. When nothing is pending, deliver."""
    lesson = db.get("lessons", lesson_id)
    if lesson["stage"] != "approval":
        return False
    waiting = db.one(
        "SELECT COUNT(*) AS n FROM proposals WHERE lesson_id = ? AND round = ? AND status IN ('pending', 'revising')", (lesson_id, lesson["round"])
    )["n"]
    if waiting:
        return False
    emit(lesson_id, "proposals_settled")
    return True


def _apply_slides(lesson: dict[str, Any]) -> list[str]:
    lesson_id, round_no = lesson["id"], lesson["round"]
    notes = []
    reorder = db.one("SELECT * FROM proposals WHERE lesson_id = ? AND round = ? AND kind = 'reorder' AND status = 'approved'", (lesson_id, round_no))
    if reorder:
        for position, slide_id in enumerate(reorder["payload"]["order"], start=1):
            db.run("UPDATE slides SET position = ? WHERE id = ? AND lesson_id = ?", (position, slide_id, lesson_id))
        notes.append("reordered the slides")
    proposals = db.q("SELECT * FROM proposals WHERE lesson_id = ? AND round = ? AND kind = 'slide' AND status = 'approved' ORDER BY id", (lesson_id, round_no))
    for proposal in proposals:
        payload = proposal["payload"]
        anchor = db.get("slides", payload["anchor_slide_id"]) if payload.get("anchor_slide_id") else None
        last = db.one("SELECT COALESCE(MAX(position), 0) AS p FROM slides WHERE lesson_id = ?", (lesson_id,))["p"]
        position = anchor["position"] if anchor else last + 1
        db.run("UPDATE slides SET position = position + 1 WHERE lesson_id = ? AND position >= ?", (lesson_id, position))
        db.insert(
            "slides", lesson_id=lesson_id, position=position, title=payload["title"], body=payload["body"],
            origin="agent", misconception_id=proposal["misconception_id"], added_round=round_no,
            extra_json={"steps": payload.get("steps") or []},
        )
        notes.append(f"added slide “{payload['title']}” at position {position}")
    return notes


def _on_settled(lesson_id: int) -> None:
    lesson = db.get("lessons", lesson_id)
    round_no = lesson["round"]
    db.log(lesson_id, NAME, "Teacher has decided on every item", "Event: approvals complete. Next: update the slides, send student help, open the follow-up quiz.", kind="decision")
    notes = _apply_slides(lesson)
    if notes:
        db.log(lesson_id, "Content Generator", "Updated the lesson slides", "; ".join(notes).capitalize() + ".", kind="action")
    reached = tutor.deliver(lesson)
    quiz_proposal = db.one("SELECT * FROM proposals WHERE lesson_id = ? AND round = ? AND kind = 'followup_quiz' AND status = 'approved'", (lesson_id, round_no))
    payload = quiz_proposal["payload"]
    audience = None
    if payload.get("audience") == "struggling":
        targets = {q.get("target") for q in payload["questions"]}
        marks = ",".join("?" for _ in targets)
        audience = [r["student_id"] for r in db.q(f"SELECT DISTINCT student_id FROM student_misconceptions WHERE status = 'active' AND misconception_id IN ({marks})", list(targets))]
    db.insert(
        "quizzes", lesson_id=lesson_id, kind="followup", round=round_no, title=payload["title"], status="open",
        questions_json=payload["questions"], audience_json=audience,
    )
    db.update("lessons", lesson_id, stage="followup_open")
    who = "the whole class" if audience is None else f"the {len(audience)} students still struggling"
    db.log(lesson_id, NAME, f"Follow-up quiz is open for {who}", f"{reached} students received personal help. Event needed: follow-up quiz closed.", kind="waiting")


# --- Check, then Repeat or stop ---

def _on_followup_closed(lesson_id: int) -> None:
    lesson = db.get("lessons", lesson_id)
    round_no = lesson["round"]
    quiz = db.one("SELECT * FROM quizzes WHERE lesson_id = ? AND kind = 'followup' AND round = ?", (lesson_id, round_no))
    db.update("lessons", lesson_id, stage="checking")
    done_marker = db.one("SELECT id FROM events WHERE lesson_id = ? AND round = ? AND kind = 'checked'", (lesson_id, round_no))
    retry: list[int] = []
    if not done_marker:
        db.log(lesson_id, NAME, "Follow-up closed. Did the fix work?", "Event: follow-up quiz closed. Next: the Grader measures every misconception again.", kind="decision")
        results = grader.check_followup(lesson, quiz)
        course_id = lesson["course_id"]
        for mis_id, result in results.items():
            mis = db.get("misconceptions", mis_id)
            help_row = db.one("SELECT approach FROM help WHERE misconception_id = ? AND round = ? LIMIT 1", (mis_id, round_no))
            approach = help_row["approach"] if help_row else "slide_only"
            started = result["fixed"] + result["still"] - result["new"]
            recovery = 1.0 if result["still"] == 0 else (result["fixed"] / started if started > 0 else 0.0)
            worked = recovery >= lesson["threshold"]
            history = [*(mis["history"] or []), {"round": round_no, "approach": approach, "before": result["before"], "after": result["after"], "fixed": result["fixed"], "still": result["still"], "recovery": round(recovery, 3), "worked": worked}]
            before_pct, after_pct = round(result["before"] * 100), round(result["after"] * 100)
            if worked:
                status = "resolved"
                verdict = f"It worked: {result['fixed']} fixed it, {result['still']} still struggling."
            elif round_no < MAX_ROUNDS:
                status = "open"
                retry.append(mis_id)
                verdict = f"Not enough: only {result['fixed']} of {started} recovered. Trying a different approach for the {result['still']} still struggling."
            else:
                status = "escalated"
                verdict = f"Still {result['still']} struggling after {round_no} rounds. Handing these students to the teacher for one-to-one help."
            db.update("misconceptions", mis_id, history_json=history, status=status)
            db.log(
                lesson_id, NAME, f"“{mis['label']}”: understanding {before_pct}% → {after_pct}%", verdict,
                kind="result", data={"misconception_id": mis_id, "before": result["before"], "after": result["after"], "worked": worked},
            )
            db.insert(
                "memory", course_id=course_id, lesson_id=lesson_id, kind="approach_result",
                title=f"{mis['label']}: {approach.replace('_', ' ')} {'worked' if worked else 'did not work'}",
                content=f"Lesson “{lesson['title']}”, misconception “{mis['label']}”: the “{approach.replace('_', ' ')}” approach took class understanding from {before_pct}% to {after_pct}% ({result['fixed']} of {started} struggling students recovered). Verdict: {'worked' if worked else 'not enough'}.",
                data_json={"misconception_id": mis_id, "approach": approach, "before": result["before"], "after": result["after"], "worked": worked, "round": round_no},
                created=db.now(),
            )
        db.log(lesson_id, "Memory", f"Saved {len(results)} results to class memory", "Future fixes for this class start from what worked here.", kind="checked")
    else:  # retry after an error in the rewrite step
        retry = [m["id"] for m in db.q("SELECT id FROM misconceptions WHERE lesson_id = ? AND status = 'open'", (lesson_id,)) if active_count(m["id"]) > 0]

    if retry:
        db.update("lessons", lesson_id, round=round_no + 1, stage="analysing")
        lesson = db.get("lessons", lesson_id)
        db.log(lesson_id, NAME, f"Round {round_no + 1}: trying another way", f"{len(retry)} misconception{'s' if len(retry) != 1 else ''} not fixed yet. Next: the Content Generator writes new help with an approach that has not been tried.", kind="decision")
        db.run("DELETE FROM proposals WHERE lesson_id = ? AND round = ?", (lesson_id, round_no + 1))
        generator.build_round(lesson, _main_quiz(lesson_id), retry)
        db.update("lessons", lesson_id, stage="approval")
        db.log(lesson_id, NAME, "Waiting for the teacher", "Event needed: teacher approval of the new help.", kind="waiting")
    else:
        _finish(lesson_id)


def build_report(lesson_id: int) -> dict[str, Any]:
    lesson = db.get("lessons", lesson_id)
    size = class_size(lesson_id)
    items = []
    struggling: dict[int, dict[str, Any]] = {}
    for mis in db.q("SELECT * FROM misconceptions WHERE lesson_id = ? ORDER BY baseline", (lesson_id,)):
        active = db.q(
            "SELECT s.id, s.name FROM student_misconceptions sm JOIN students s ON s.id = sm.student_id WHERE sm.misconception_id = ? AND sm.status = 'active' ORDER BY s.name",
            (mis["id"],),
        )
        final = round(1 - len(active) / max(1, size), 4)
        slide = db.one("SELECT title, position FROM slides WHERE lesson_id = ? AND misconception_id = ?", (lesson_id, mis["id"]))
        items.append({
            "id": mis["id"], "label": mis["label"], "status": mis["status"], "baseline": mis["baseline"], "final": final,
            "history": mis["history"] or [], "still": [a["name"] for a in active], "slide": slide,
        })
        for a in active:
            struggling.setdefault(a["id"], {"id": a["id"], "name": a["name"], "misconceptions": []})["misconceptions"].append(mis["label"])
    return {"class_size": size, "rounds": lesson["round"], "items": items, "struggling": sorted(struggling.values(), key=lambda s: s["name"])}


def _finish(lesson_id: int) -> None:
    lesson = db.get("lessons", lesson_id)
    report = build_report(lesson_id)
    lines = []
    for item in report["items"]:
        steps = "; ".join(f"round {h['round']} ({h['approach'].replace('_', ' ')} approach): {round(h['before'] * 100)}% -> {round(h['after'] * 100)}%" for h in item["history"])
        lines.append(f"- {item['label']}: understanding {round(item['baseline'] * 100)}% before, {round(item['final'] * 100)}% now. {steps}. Status: {item['status']}. Still struggling: {', '.join(item['still']) or 'nobody'}." + (f" New slide: “{item['slide']['title']}”." if item["slide"] else ""))
    if report["items"]:
        try:
            summary = llm.ask_text(
                "You are the Orchestrator of a teaching assistant, writing the closing note for the teacher. Two or three plain sentences, at most 60 words, no lists. "
                "A table next to your note already shows every number, so do not list them: say the one thing that mattered most, which approach worked (and which did not, if a retry was needed), "
                "and how many students still need the teacher. Use only the facts given. Write in the language of the lesson title.",
                f"Lesson: {lesson['title']}. Class size: {report['class_size']}. Rounds run: {report['rounds']}.\n" + "\n".join(lines),
                max_tokens=4000,
                cache=True,
            )
        except llm.LLMError:
            best = max(report["items"], key=lambda i: i["final"] - i["baseline"])
            summary = f"“{best['label']}” improved by {round((best['final'] - best['baseline']) * 100)} points. {len(report['struggling'])} students are still struggling."
    else:
        summary = "The quiz showed no shared misconception. Wrong answers were individual slips, so no change to the material is needed."
    report["summary"] = summary
    db.update("lessons", lesson_id, report_json=report, stage="done")
    for student in report["struggling"]:
        db.insert(
            "memory", course_id=lesson["course_id"], lesson_id=lesson_id, kind="student_flag", title=f"{student['name']} needs one-to-one help",
            content=f"After “{lesson['title']}”, {student['name']} still holds: {', '.join(student['misconceptions'])}.", data_json={"student_id": student["id"]}, created=db.now(),
        )
    db.log(lesson_id, NAME, "Loop closed. Report ready", f"{len(report['struggling'])} students still need the teacher. The full report is on the lesson page.", kind="report")
