"""Simulated students for demos.

Each simulated student holds hidden misconceptions the agents never see: they
only see the answers. Help that reaches a student makes most of them learn; one
misconception is 'stubborn' and mostly resists the first approach, so the loop
has to try again.
"""
from __future__ import annotations

import random
import re
import secrets
from typing import Any

from . import db, llm
from .agents.common import STYLE, LETTERS

NAMES = [
    "Ahmed Hassan", "Mariam Adel", "Omar Khaled", "Nour El-Din", "Salma Tarek", "Youssef Ali", "Habiba Mostafa", "Karim Samir",
    "Farida Mahmoud", "Ziad Ashraf", "Malak Ibrahim", "Mohamed Fathy", "Jana Sherif", "Abdelrahman Nabil", "Hana Wael", "Seif Hany",
    "Laila Amr", "Mostafa Gamal", "Rawan Essam", "Hamza Osama", "Yasmin Hossam", "Tarek Magdy", "Nada Ayman", "Adham Yasser",
    "Menna Reda", "Hussein Fouad", "Logain Sameh", "Marwan Ehab", "Sara Medhat", "Ali Ramadan", "Dina Hazem", "Khaled Zaki",
    "Aya Lotfy", "Belal Emad", "Reem Shawky", "Fares Atef", "Toqa Mansour", "Hazem Raouf", "Joudy Kamal", "Eyad Sobhy",
]

LEARN = 0.85
STUBBORN_FIRST = 0.25


def add_students(course_id: int, count: int) -> int:
    existing = {s["name"] for s in db.q("SELECT name FROM students WHERE course_id = ?", (course_id,))}
    added = 0
    for name in NAMES:
        if added >= count:
            break
        if name not in existing:
            db.insert("students", course_id=course_id, name=name, simulated=1, token=secrets.token_urlsafe(18))
            added += 1
    return added


def _sim_students(course_id: int) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM students WHERE course_id = ? AND simulated = 1 ORDER BY id", (course_id,))


def _invent_hidden(lesson: dict[str, Any], quiz: dict[str, Any]) -> list[dict[str, Any]]:
    """For a teacher's own quiz: ask the model which wrong beliefs a real class would plausibly bring."""
    lines = []
    for question in quiz["questions"]:
        if question["type"] == "mcq":
            options = " | ".join(f"{LETTERS[i]}. {o}{' (correct)' if i == question['correct_index'] else ''}" for i, o in enumerate(question["options"]))
            lines.append(f"[{question['id']}] {question['prompt']}\n    {options}")
        else:
            lines.append(f"[{question['id']}] ({'write code' if question['type'] == 'code' else 'written answer'}) {question['prompt']}\n    Model answer: {question.get('answer', '')}")
    result = llm.ask_json(
        "You design a realistic simulated class for testing a teaching tool. Given a quiz, name 2 or 3 common wrong beliefs real students bring to this topic. "
        "For each, list the questions it affects and the wrong answer it leads to there: for multiple choice the option letter, for written questions a short wrong answer a student would write, "
        "for code questions only the code such a student would hand in, with no comment about the mistake: it follows the model answer's style but goes wrong exactly where the belief bites (keep it under 25 lines). "
        "Each belief should affect at least 2 questions when the quiz allows. Never use the correct answer. " + STYLE,
        f"LESSON: {lesson['title']}\n\n" + "\n".join(lines),
        {
            "type": "object",
            "properties": {
                "beliefs": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string"},
                            "label": {"type": "string"},
                            "answers": {"type": "array", "items": {"type": "object", "properties": {"question_id": {"type": "string"}, "answer": {"type": "string"}}}},
                        },
                    },
                }
            },
        },
        name="hidden_beliefs",
        max_tokens=9000,
    )
    by_id = {q["id"]: q for q in quiz["questions"]}
    hidden = []
    shares = [0.45, 0.27, 0.17]
    for index, belief in enumerate(result.get("beliefs", [])[:3]):
        answers: dict[str, Any] = {}
        for item in belief.get("answers", []):
            question = by_id.get(item.get("question_id", ""))
            if not question:
                continue
            if question["type"] == "mcq":
                option = LETTERS.find(str(item.get("answer", "")).strip()[:1].upper())
                if 0 <= option < len(question["options"]) and option != question["correct_index"]:
                    answers[question["id"]] = option
            elif str(item.get("answer", "")).strip():
                text = str(item["answer"]).strip()
                if question["type"] == "code":  # code only: no fences, no note to the marker
                    fenced = re.search(r"```[\w+-]*\n(.*?)```", text, flags=re.S)
                    text = (fenced.group(1) if fenced else text).strip()
                answers[question["id"]] = text
        if answers:
            hidden.append({"key": belief["key"], "label": belief["label"], "share": shares[index], "stubborn": index == 1, "answers": answers})
    return hidden


def ensure_plan(lesson: dict[str, Any], quiz: dict[str, Any]) -> dict[str, Any]:
    plan = lesson.get("sim_plan") or {}
    students = _sim_students(lesson["course_id"])
    if "hidden" not in plan:
        plan["hidden"] = _invent_hidden(lesson, quiz)
    if "holds" not in plan:
        rng = random.Random(lesson["id"] * 977)
        ids = [s["id"] for s in students]
        holds: dict[str, list[str]] = {str(i): [] for i in ids}
        for hidden in plan["hidden"]:
            if "slots" in hidden:  # demo: fixed positions in the roster, so the story is the same every run
                chosen = [ids[i] for i in hidden["slots"] if i < len(ids)]
            else:
                chosen = rng.sample(ids, min(len(ids), max(1, round(hidden["share"] * len(ids)))))
            for student_id in chosen:
                holds[str(student_id)].append(hidden["key"])
        plan["holds"] = holds
    db.update("lessons", lesson["id"], sim_plan_json=plan)
    return plan


def _wrong(question: dict[str, Any], rng: random.Random, avoid: int | None = None) -> Any:
    if question.get("type", "mcq") != "mcq":
        return rng.choice(["not sure", "I don't know", ""])
    choices = [i for i in range(len(question["options"])) if i != question["correct_index"] and i != avoid]
    return rng.choice(choices or [i for i in range(len(question["options"])) if i != question["correct_index"]])


def _right(question: dict[str, Any]) -> Any:
    return question["correct_index"] if question.get("type", "mcq") == "mcq" else question.get("answer", "")


def answer_main(lesson: dict[str, Any], quiz: dict[str, Any]) -> int:
    plan = ensure_plan(lesson, quiz)
    done = {s["student_id"] for s in db.q("SELECT student_id FROM submissions WHERE quiz_id = ?", (quiz["id"],))}
    count = 0
    # Seeds use the student's place in the roster, not database ids, so the same class answers the same way every run.
    for index, student in enumerate(_sim_students(lesson["course_id"])):
        if student["id"] in done:
            continue
        rng = random.Random(f"main-{index}")
        held = plan["holds"].get(str(student["id"]), [])
        answers = {}
        for question in quiz["questions"]:
            # hidden beliefs are listed in order of precedence
            belief = next((h for h in plan["hidden"] if h["key"] in held and question["id"] in h["answers"]), None)
            if belief:
                answers[question["id"]] = belief["answers"][question["id"]]
            elif rng.random() < 0.04:
                answers[question["id"]] = _wrong(question, rng)
            else:
                answers[question["id"]] = _right(question)
        db.insert("submissions", quiz_id=quiz["id"], student_id=student["id"], answers_json=answers, created=db.now())
        count += 1
    return count


def _hidden_for(plan: dict[str, Any], mis: dict[str, Any]) -> dict[str, Any] | None:
    """Which hidden belief a detected misconception corresponds to: the one sharing the most wrong answers."""
    best, best_score = None, 0
    for hidden in plan.get("hidden", []):
        score = 0
        for signal in mis["signals"]:
            wanted = hidden["answers"].get(signal["question_id"])
            if wanted is None:
                continue
            if ("option" in signal and wanted == signal["option"]) or ("text" in signal and str(wanted).strip().lower() == signal["text"]):
                score += 1
        if score > best_score:
            best, best_score = hidden, score
    return best


def answer_followup(lesson: dict[str, Any], quiz: dict[str, Any]) -> int:
    """Simulated students read their help, practise, (mostly) learn, then sit the follow-up."""
    plan = lesson.get("sim_plan") or {"hidden": [], "holds": {}}
    round_no = quiz["round"]
    sim_ids = {s["id"] for s in _sim_students(lesson["course_id"])}
    mapping = {m["id"]: _hidden_for(plan, m) for m in db.q("SELECT * FROM misconceptions WHERE lesson_id = ?", (lesson["id"],))}

    # 1. Learning: of the students who got help for a belief this round, a fixed share drop it.
    learned_marks = plan.setdefault("learned_rounds", [])
    if round_no not in learned_marks:
        for mis_id, hidden in mapping.items():
            rows = [r for r in db.q("SELECT * FROM help WHERE misconception_id = ? AND round = ?", (mis_id, round_no)) if r["student_id"] in sim_ids]
            rng = random.Random(f"learn-{hidden['key'] if hidden else 'none'}-{round_no}")
            rng.shuffle(rows)
            holders = [r for r in rows if hidden and hidden["key"] in plan["holds"].get(str(r["student_id"]), [])]
            rate = STUBBORN_FIRST if hidden and hidden.get("stubborn") and round_no == 1 else LEARN
            quota = round(rate * len(holders))
            for index, row in enumerate(rows):
                learns = row not in holders or holders.index(row) < quota
                if learns and row in holders:
                    plan["holds"][str(row["student_id"])].remove(hidden["key"])
                practice = row["payload"]["practice"]
                results = {}
                for i, question in enumerate(practice):
                    ok = learns and not (i == 0 and index % 3 == 0)  # learners often miss the first one, then get it
                    choice = question["correct_index"] if ok else question.get("trap_index", _wrong(question, rng))
                    results[str(i)] = {"choice": choice, "correct": choice == question["correct_index"]}
                db.update("help", row["id"], results_json=results)
        learned_marks.append(round_no)
        db.update("lessons", lesson["id"], sim_plan_json=plan)

    # 2. Answer the follow-up.
    audience = set(quiz["audience"]) if quiz.get("audience") else None
    done = {s["student_id"] for s in db.q("SELECT student_id FROM submissions WHERE quiz_id = ?", (quiz["id"],))}
    count = 0
    for index, student_id in enumerate(sorted(sim_ids)):
        if student_id in done or (audience is not None and student_id not in audience):
            continue
        rng = random.Random(f"follow-{round_no}-{index}")
        held = plan["holds"].get(str(student_id), [])
        answers = {}
        for question in quiz["questions"]:
            hidden = mapping.get(question.get("target"))
            if hidden and hidden["key"] in held:
                lucky = rng.random() < 0.04
                answers[question["id"]] = _right(question) if lucky else question.get("trap_index", _wrong(question, rng))
            elif rng.random() < 0.02:
                answers[question["id"]] = _wrong(question, rng, avoid=question.get("trap_index"))
            else:
                answers[question["id"]] = _right(question)
        db.insert("submissions", quiz_id=quiz["id"], student_id=student_id, answers_json=answers, created=db.now())
        count += 1
    return count
