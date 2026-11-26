"""The demo lesson: Python loops, with gaps a real deck could have, and a 10-question quiz."""
from __future__ import annotations

import json
import os
import random
import string
from pathlib import Path

from . import db, sim

LESSON_TITLE = "Loops in Python"

SLIDES = [
    ("Why loops?", "Programs often repeat the same step many times: greet every student, add up every price, check every password attempt.\n\nA **loop** lets us write the step once and have Python repeat it.\n\nPython has two kinds: `for` and `while`."),
    ("The for loop", "A `for` loop runs its body once for each item in a sequence.\n\n```python\nfor item in sequence:\n    do_something(item)\n```\n\nThe indented lines are the **body**. The variable (`item`) takes a new value on every pass."),
    ("Looping over a list", "```python\nnames = [\"Ali\", \"Sara\", \"Omar\"]\nfor name in names:\n    print(\"Hello\", name)\n```\n\nOutput:\n\n```\nHello Ali\nHello Sara\nHello Omar\n```\n\nThree items, so the body runs three times."),
    ("The range() function", "`range()` gives us a sequence of numbers to loop over.\n\n```python\nfor i in range(5):\n    print(i)\n```\n\nUse `range()` whenever you want to repeat something a certain number of times, or need a counter."),
    ("range() with start and step", "`range(start, stop)` counts from start to stop.\n\n`range(start, stop, step)` jumps by `step` each time.\n\n```python\nrange(2, 10)\nrange(0, 20, 5)\n```"),
    ("The while loop", "A `while` loop keeps running as long as its condition is true. When the condition becomes false, the loop stops.\n\n```python\ncount = 0\nwhile count < 3:\n    print(\"working\")\n    count = count + 1\n```\n\nMake sure something in the body changes the condition, or the loop never ends."),
    ("Accumulators", "A common pattern: start a variable at zero and add to it inside the loop.\n\n```python\ntotal = 0\nfor price in [20, 35, 15]:\n    total = total + price\nprint(total)   # 70\n```\n\n`total` is called an **accumulator**."),
    ("Examples", "Sum of the numbers 1 to n:\n\n```python\ntotal = 0\nfor i in range(1, n + 1):\n    total += i\n```\n\nCountdown:\n\n```python\nt = 10\nwhile t > 0:\n    t = t - 3\nprint(t)\n```\n\nMultiplication table:\n\n```python\nfor i in range(1, 11):\n    print(7 * i)\n```"),
    ("break and continue", "`break` and `continue` change the normal flow of a loop.\n\n`break` exits the loop. `continue` skips.\n\n```python\nfor attempt in range(3):\n    password = input()\n    if password == secret:\n        break\n```"),
    ("Summary", "- `for` repeats once per item in a sequence\n- `range()` makes number sequences\n- `while` repeats while a condition is true\n- Accumulators collect a result across passes\n- `break` and `continue` change the flow"),
]


def _q(qid, prompt, options, correct, topic):
    return {"id": qid, "type": "mcq", "prompt": prompt, "options": options, "correct_index": correct, "topic": topic, "explanation": ""}


QUESTIONS = [
    _q("q1", "What does a `for` loop over a list do?", ["Runs its body once for each item in the list", "Runs its body once, with the whole list", "Runs until the list is empty, removing items", "Runs forever unless stopped"], 0, "for loop"),
    _q("q2", "How many times does this print \"hi\"?\n\n```python\nfor i in range(4):\n    print(\"hi\")\n```", ["3", "4", "5", "It gives an error"], 1, "range"),
    _q("q3", "What is the output?\n\n```python\nfor name in [\"Ali\", \"Sara\"]:\n    print(name)\n```", ["Ali", "Ali Sara (on two lines)", "Sara", "name name"], 1, "for loop"),
    _q("q4", "What is the LAST number printed?\n\n```python\nfor i in range(1, 6):\n    print(i)\n```", ["4", "5", "6", "7"], 1, "range"),
    _q("q5", "What does this print?\n\n```python\ntotal = 0\nfor n in [2, 4, 6]:\n    total += n\nprint(total)\n```", ["6", "12", "0", "246"], 1, "accumulator"),
    _q("q6", "What does this print?\n\n```python\nx = 0\nwhile x < 3:\n    x = x + 2\n    print(x)\n```", ["2", "2 then 4", "0 then 2", "2 then 4 then 6"], 1, "while loop"),
    _q("q7", "Which one gives exactly the numbers 1, 2, 3, ... 10?", ["range(10)", "range(1, 10)", "range(1, 11)", "range(0, 10)"], 2, "range"),
    _q("q8", "What does this print?\n\n```python\nfor i in range(5):\n    if i == 2:\n        continue\n    print(i)\n```", ["0 1", "0 1 3 4", "0 1 2 3 4", "0 1 3 4 5"], 1, "continue"),
    _q("q9", "What does this print?\n\n```python\nn = 10\nwhile n > 0:\n    n = n - 4\nprint(n)\n```", ["0", "2", "-2", "6"], 2, "while loop"),
    _q("q10", "What does this print?\n\n```python\ncount = 0\nfor i in range(1, 5):\n    if i % 2 == 0:\n        continue\n    count += 1\nprint(count)\n```", ["1", "2", "3", "4"], 1, "continue"),
]

# Hidden beliefs of the simulated class, in order of precedence. The agents never read this.
HIDDEN = [
    {"key": "continue_ends_loop", "label": "continue ends the loop like break", "stubborn": False, "slots": list(range(19, 24)), "answers": {"q8": 0, "q10": 0}},
    {"key": "while_never_passes_limit", "label": "a while loop stops before its condition can become false", "stubborn": True, "slots": list(range(13, 21)), "answers": {"q6": 0, "q9": 1}},
    {"key": "range_stop_inclusive", "label": "range includes its stop value", "stubborn": False, "slots": list(range(0, 18)), "answers": {"q2": 2, "q4": 2, "q7": 1, "q8": 3, "q10": 2}},
]


def new_code() -> str:
    while True:
        code = "".join(random.choice(string.ascii_uppercase) for _ in range(3)) + "".join(random.choice(string.digits) for _ in range(3))
        if not db.one("SELECT id FROM courses WHERE code = ?", (code,)):
            return code


REAL_DECK = Path(__file__).resolve().parents[2] / "samples" / "giu" / "queues.pdf"


def create_demo() -> int:
    """A class of 30 simulated students and a lesson with its quiz open, ready to simulate.

    When a real lecture deck is on this computer (samples/giu/queues.pdf, not in the repository),
    the demo runs on it; otherwise on the built-in loops lesson.
    """
    if REAL_DECK.exists() and os.environ.get("LOOPWISE_DEMO") != "builtin":
        return _create_real()
    course_id = db.insert("courses", name="CS101: Intro to Programming", code=new_code(), created=db.now())
    sim.add_students(course_id, 30)
    lesson_id = db.insert(
        "lessons", course_id=course_id, title=LESSON_TITLE, stage="quiz_open", round=0, threshold=0.65,
        sim_plan_json={"hidden": HIDDEN}, created=db.now(),
    )
    for position, (title, body) in enumerate(SLIDES, start=1):
        db.insert("slides", lesson_id=lesson_id, position=position, title=title, body=body, origin="original")
    db.insert("quizzes", lesson_id=lesson_id, kind="main", round=0, title="Loops quiz", status="open", questions_json=QUESTIONS)
    db.log(lesson_id, "Orchestrator", "Lesson ready", f"{len(SLIDES)} slides and a {len(QUESTIONS)}-question quiz. Waiting for students to answer.", kind="waiting")
    return lesson_id


def _create_real() -> int:
    from . import deck

    plan = json.loads((Path(__file__).parent / "demo_queues.json").read_text())
    data = REAL_DECK.read_bytes()
    slides, theme, background = deck.read_pdf(data)
    course_id = db.insert("courses", name=plan["course"], code=new_code(), created=db.now())
    sim.add_students(course_id, 30)
    lesson_id = db.insert(
        "lessons", course_id=course_id, title=plan["title"], stage="quiz_open", round=0, threshold=0.65,
        sim_plan_json={"hidden": plan["hidden"]}, created=db.now(),
    )
    for position, slide in enumerate(slides, start=1):
        db.insert("slides", lesson_id=lesson_id, position=position, title=slide["title"], body=slide["body"], origin="original", page=slide["page"])
    deck.save(lesson_id, theme, background, data)
    db.insert("quizzes", lesson_id=lesson_id, kind="main", round=0, title=plan["quiz_title"], status="open", questions_json=plan["questions"])
    db.log(lesson_id, "Orchestrator", "Lesson ready", f"{len(slides)} slides and a {len(plan['questions'])}-question quiz. Waiting for students to answer.", kind="waiting")
    return lesson_id
