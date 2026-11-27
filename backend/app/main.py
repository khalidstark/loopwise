"""HTTP API for Loopwise."""
from __future__ import annotations

import hmac
import os
import re
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import curriculum, db, deck, demo, ingest, llm, sim
from .agents import generator, grader, orchestrator, tutor
from .agents.common import answer_label, class_size, lesson_slides, normalise_questions

app = FastAPI(title="Loopwise")

# Routes a student may call; each one identifies the student by their secret token.
STUDENT_ROUTES = re.compile(r"^/api/(health|join|me(/.*)?|quizzes/\d+/submit|help/\d+/(practice|ask))$")


@app.middleware("http")
async def teacher_lock(request: Request, call_next):
    """Everything else under /api is the teacher's.

    With LOOPWISE_TEACHER_KEY set, the key must be sent. Without it, teacher routes
    answer only to this computer, so a server reachable on a network is never open.
    """
    key = os.environ.get("LOOPWISE_TEACHER_KEY", "").strip()
    path = request.url.path
    if path.startswith("/api/") and not STUDENT_ROUTES.match(path):
        if key:
            if not hmac.compare_digest(request.headers.get("x-teacher-key", ""), key):
                return JSONResponse({"detail": "Teacher key needed."}, status_code=401)
        elif (request.client.host if request.client else "") not in ("127.0.0.1", "::1", "localhost"):
            return JSONResponse({"detail": "Teacher pages only open on the computer running Loopwise. Start it with LOOPWISE_TEACHER_KEY to use them from elsewhere."}, status_code=401)
    return await call_next(request)


def student_from(token: str | None) -> dict[str, Any]:
    student = db.one("SELECT * FROM students WHERE token = ?", (token,)) if token else None
    if not student:
        raise HTTPException(401, "Join your class again to continue.")
    return student


def need(row: Any, what: str = "Not found") -> Any:
    if not row:
        raise HTTPException(404, what)
    return row


def guard_llm(work):
    try:
        return work()
    except llm.LLMError as error:
        raise HTTPException(502, str(error))


# ---------- teacher: home ----------

@app.get("/api/health")
def health():
    return {"ok": True, "model": llm.model(), "has_key": llm.has_key()}


@app.get("/api/teacher")
def teacher_home():
    courses = db.q("SELECT * FROM courses ORDER BY id DESC")
    for course in courses:
        course["students"] = db.one("SELECT COUNT(*) AS n FROM students WHERE course_id = ?", (course["id"],))["n"]
        lessons = db.q("SELECT id, title, stage, round, busy, error, created FROM lessons WHERE course_id = ? ORDER BY id DESC", (course["id"],))
        for lesson in lessons:
            lesson["pending"] = db.one("SELECT COUNT(*) AS n FROM proposals WHERE lesson_id = ? AND status = 'pending'", (lesson["id"],))["n"]
            lesson["misconceptions"] = db.one("SELECT COUNT(*) AS n FROM misconceptions WHERE lesson_id = ?", (lesson["id"],))["n"]
            cover = db.one("SELECT id FROM slides WHERE lesson_id = ? ORDER BY position LIMIT 1", (lesson["id"],))
            lesson["cover"] = cover["id"] if cover else None
        course["lessons"] = lessons
    return {"courses": courses}


@app.post("/api/demo")
def make_demo():
    return {"lesson_id": demo.create_demo()}


class CourseIn(BaseModel):
    name: str


@app.post("/api/courses")
def create_course(body: CourseIn):
    name = body.name.strip() or "My class"
    course_id = db.insert("courses", name=name, code=demo.new_code(), created=db.now())
    return db.get("courses", course_id)


class CountIn(BaseModel):
    count: int = 30


@app.post("/api/courses/{course_id}/simulated")
def add_simulated(course_id: int, body: CountIn):
    need(db.get("courses", course_id))
    return {"added": sim.add_students(course_id, max(1, min(40, body.count)))}


@app.delete("/api/courses/{course_id}")
def delete_course(course_id: int):
    for lesson in db.q("SELECT id FROM lessons WHERE course_id = ?", (course_id,)):
        delete_lesson(lesson["id"])
    db.run("DELETE FROM students WHERE course_id = ?", (course_id,))
    db.run("DELETE FROM memory WHERE course_id = ?", (course_id,))
    db.run("DELETE FROM courses WHERE id = ?", (course_id,))
    return {"ok": True}


# ---------- teacher: lesson setup ----------

@app.post("/api/lessons")
async def create_lesson(
    title: str = Form(...),
    course_id: int | None = Form(None),
    course_name: str = Form(""),
    text: str = Form(""),
    file: UploadFile | None = File(None),
):
    if file is not None and file.filename:
        data = await file.read()
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(413, "That file is over 25 MB.")
        try:
            source = ingest.read_deck(file.filename, data)
        except Exception:
            raise HTTPException(400, "Couldn't read that file. Use a PDF, PPTX, or a text/markdown file.")
    else:
        source = {"slides": ingest.from_text(text), "theme": None, "background": None, "pdf": None}
    slides = source["slides"][:120]
    if sum(len(s["body"]) + len(s["title"]) for s in slides) < 40:
        raise HTTPException(400, "No text found in the material. A scanned PDF has no text to read; paste the text instead.")
    if course_id is None:
        course_id = db.insert("courses", name=course_name.strip() or "My class", code=demo.new_code(), created=db.now())
    need(db.get("courses", course_id), "Class not found")
    lesson_id = db.insert("lessons", course_id=course_id, title=title.strip() or "Untitled lesson", stage="setup", round=0, threshold=0.65, created=db.now())
    for position, slide in enumerate(slides, start=1):
        db.insert("slides", lesson_id=lesson_id, position=position, title=slide["title"], body=slide["body"], origin="original", page=slide.get("page"))
    if source["theme"]:
        deck.save(lesson_id, source["theme"], source["background"], source["pdf"])
    db.log(lesson_id, "Orchestrator", "Material received", f"Read {len(slides)} slides. Next: add a quiz.", kind="waiting")
    return {"lesson_id": lesson_id}


@app.delete("/api/lessons/{lesson_id}")
def delete_lesson(lesson_id: int):
    for quiz in db.q("SELECT id FROM quizzes WHERE lesson_id = ?", (lesson_id,)):
        db.run("DELETE FROM submissions WHERE quiz_id = ?", (quiz["id"],))
    for mis in db.q("SELECT id FROM misconceptions WHERE lesson_id = ?", (lesson_id,)):
        db.run("DELETE FROM student_misconceptions WHERE misconception_id = ?", (mis["id"],))
    for table in ("quizzes", "misconceptions", "slides", "proposals", "help", "events", "memory"):
        db.run(f"DELETE FROM {table} WHERE lesson_id = ?", (lesson_id,))
    db.run("DELETE FROM lessons WHERE id = ?", (lesson_id,))
    deck.drop(lesson_id)
    return {"ok": True}


def _set_main_quiz(lesson_id: int, quiz: dict[str, Any], part: str = "quiz") -> dict[str, Any]:
    """Students answer one set of questions made of two parts, a quiz and an assignment. Setting a part replaces that part only."""
    if not quiz["questions"]:
        raise HTTPException(422, "No questions could be read from that.")
    part = "assignment" if part == "assignment" else "quiz"
    existing = db.one("SELECT * FROM quizzes WHERE lesson_id = ? AND kind = 'main'", (lesson_id,))
    if existing and existing["status"] != "draft":
        raise HTTPException(409, "The quiz is already open.")
    kept = [q for q in (existing["questions"] if existing else []) if q.get("source", "quiz") != part]
    fresh = [{**q, "source": part, "id": f"{'a' if part == 'assignment' else 'q'}{i}"} for i, q in enumerate(quiz["questions"], start=1)]
    questions = normalise_questions(sorted(kept + fresh, key=lambda q: q.get("source", "quiz") != "quiz"))
    both = {q.get("source", "quiz") for q in questions} == {"quiz", "assignment"}
    lesson = db.get("lessons", lesson_id)
    title = f"{lesson['title']}: quiz and assignment" if both else quiz["title"]
    if existing:
        db.update("quizzes", existing["id"], title=title, questions_json=questions)
        return db.get("quizzes", existing["id"])
    quiz_id = db.insert("quizzes", lesson_id=lesson_id, kind="main", round=0, title=title, status="draft", questions_json=questions)
    return db.get("quizzes", quiz_id)


@app.post("/api/lessons/{lesson_id}/quiz/generate")
def quiz_generate(lesson_id: int, body: CountIn):
    lesson = need(db.get("lessons", lesson_id))
    quiz = guard_llm(lambda: generator.write_quiz(lesson, max(3, min(15, body.count))))
    return _set_main_quiz(lesson_id, quiz)


@app.post("/api/lessons/{lesson_id}/quiz/import")
async def quiz_import(lesson_id: int, text: str = Form(""), part: str = Form("quiz"), file: UploadFile | None = File(None)):
    need(db.get("lessons", lesson_id))
    if file is not None and file.filename:
        try:
            text = ingest.file_text(file.filename, await file.read())
        except Exception:
            raise HTTPException(400, "Couldn't read that file.")
    if not text.strip():
        raise HTTPException(400, "Paste the quiz text or choose a file.")
    quiz = guard_llm(lambda: generator.read_quiz(text, 6 if part == "assignment" else 12))
    return _set_main_quiz(lesson_id, quiz, part)


class QuizIn(BaseModel):
    title: str
    questions: list[dict[str, Any]]


@app.put("/api/quizzes/{quiz_id}")
def quiz_save(quiz_id: int, body: QuizIn):
    quiz = need(db.get("quizzes", quiz_id))
    if quiz["status"] != "draft":
        raise HTTPException(409, "The quiz is already open and can't be edited.")
    questions = normalise_questions(body.questions)
    if not questions:
        raise HTTPException(422, "A quiz needs at least one question.")
    db.update("quizzes", quiz_id, title=body.title.strip() or quiz["title"], questions_json=questions)
    return db.get("quizzes", quiz_id)


@app.post("/api/quizzes/{quiz_id}/open")
def quiz_open(quiz_id: int):
    quiz = need(db.get("quizzes", quiz_id))
    if quiz["status"] == "draft":
        db.update("quizzes", quiz_id, status="open")
        db.update("lessons", quiz["lesson_id"], stage="quiz_open")
        db.log(quiz["lesson_id"], "Orchestrator", "Quiz opened for the class", "Waiting for students to answer. Event needed: quiz closed.", kind="waiting")
    return {"ok": True}


@app.post("/api/quizzes/{quiz_id}/simulate")
def quiz_simulate(quiz_id: int):
    quiz = need(db.get("quizzes", quiz_id))
    if quiz["status"] != "open":
        raise HTTPException(409, "This quiz is not open.")
    lesson = db.get("lessons", quiz["lesson_id"])
    if not db.one("SELECT id FROM students WHERE course_id = ? AND simulated = 1", (lesson["course_id"],)):
        sim.add_students(lesson["course_id"], 30)
    count = guard_llm(lambda: sim.answer_main(lesson, quiz) if quiz["kind"] == "main" else sim.answer_followup(lesson, quiz))
    if count:
        what = "the quiz" if quiz["kind"] == "main" else "their help, the practice and the follow-up quiz"
        db.log(lesson["id"], "Simulated class", f"{count} simulated students finished {what}", "Simulated students hold hidden misconceptions. The agents only see their answers.", kind="sim")
    return {"submitted": count}


@app.post("/api/quizzes/{quiz_id}/close")
def quiz_close(quiz_id: int):
    quiz = need(db.get("quizzes", quiz_id))
    lesson = db.get("lessons", quiz["lesson_id"])
    if quiz["status"] != "open":
        raise HTTPException(409, "This quiz is not open.")
    if lesson["busy"]:
        raise HTTPException(409, "The agents are still working.")
    if not db.one("SELECT id FROM submissions WHERE quiz_id = ?", (quiz_id,)):
        raise HTTPException(409, "Nobody has answered yet.")
    db.update("quizzes", quiz_id, status="closed")
    orchestrator.emit(lesson["id"], "main_quiz_closed" if quiz["kind"] == "main" else "followup_closed")
    return {"ok": True}


@app.post("/api/lessons/{lesson_id}/retry")
def lesson_retry(lesson_id: int):
    """After an agent error: run the interrupted step again."""
    lesson = need(db.get("lessons", lesson_id))
    if lesson["busy"]:
        raise HTTPException(409, "The agents are still working.")
    stage = lesson["stage"]
    if db.one("SELECT id FROM proposals WHERE lesson_id = ? AND status = 'revising'", (lesson_id,)):
        db.run("UPDATE proposals SET status = 'pending' WHERE lesson_id = ? AND status = 'revising'", (lesson_id,))
        db.update("lessons", lesson_id, error=None)
    elif stage == "analysing" and lesson["round"] <= 1:
        orchestrator.emit(lesson_id, "main_quiz_closed")
    elif stage in ("analysing", "checking"):
        if stage == "analysing":
            db.update("lessons", lesson_id, round=lesson["round"] - 1)
        orchestrator.emit(lesson_id, "followup_closed")
    elif stage == "approval":
        db.update("lessons", lesson_id, error=None)
        orchestrator.settle_if_ready(lesson_id)
    else:
        db.update("lessons", lesson_id, error=None)
    return {"ok": True}


# ---------- teacher: approvals ----------

def _proposal(proposal_id: int) -> dict[str, Any]:
    proposal = need(db.get("proposals", proposal_id))
    lesson = db.get("lessons", proposal["lesson_id"])
    if lesson["stage"] != "approval" or proposal["round"] != lesson["round"]:
        raise HTTPException(409, "This item is no longer open for review.")
    return proposal


class NoteIn(BaseModel):
    note: str = ""


class PayloadIn(BaseModel):
    payload: dict[str, Any]


@app.post("/api/proposals/{proposal_id}/approve")
def proposal_approve(proposal_id: int):
    proposal = _proposal(proposal_id)
    if proposal["status"] != "pending":
        raise HTTPException(409, "This item is not waiting for a decision.")
    db.update("proposals", proposal_id, status="approved")
    db.log(proposal["lesson_id"], "Teacher", f"Approved: {proposal['title']}", "Edited by the teacher before approving." if proposal["edited"] else "", kind="human")
    orchestrator.settle_if_ready(proposal["lesson_id"])
    return {"ok": True}


@app.post("/api/lessons/{lesson_id}/approve-all")
def approve_all(lesson_id: int):
    lesson = need(db.get("lessons", lesson_id))
    pending = db.q("SELECT * FROM proposals WHERE lesson_id = ? AND round = ? AND status = 'pending'", (lesson_id, lesson["round"]))
    if lesson["stage"] != "approval" or not pending:
        raise HTTPException(409, "Nothing is waiting for approval.")
    for proposal in pending:
        db.update("proposals", proposal["id"], status="approved")
    db.log(lesson_id, "Teacher", f"Approved all {len(pending)} items", "", kind="human")
    orchestrator.settle_if_ready(lesson_id)
    return {"ok": True}


@app.post("/api/proposals/{proposal_id}/drop")
def proposal_drop(proposal_id: int):
    proposal = _proposal(proposal_id)
    if proposal["kind"] == "followup_quiz":
        raise HTTPException(409, "The follow-up quiz is how the fix gets checked. Edit it or send it back instead.")
    db.update("proposals", proposal_id, status="rejected")
    db.log(proposal["lesson_id"], "Teacher", f"Dropped: {proposal['title']}", "It will not be used.", kind="human")
    orchestrator.settle_if_ready(proposal["lesson_id"])
    return {"ok": True}


@app.post("/api/proposals/{proposal_id}/send-back")
def proposal_send_back(proposal_id: int, body: NoteIn):
    proposal = _proposal(proposal_id)
    note = body.note.strip()
    if not note:
        raise HTTPException(422, "Say what should change.")
    if proposal["kind"] == "reorder":
        raise HTTPException(409, "Approve or drop the reorder.")
    db.update("proposals", proposal_id, status="revising", teacher_note=note)
    db.log(proposal["lesson_id"], "Teacher", f"Sent back: {proposal['title']}", f"Note: {note}", kind="human")
    orchestrator.emit(proposal["lesson_id"], "proposal_sent_back", proposal_id=proposal_id, note=note)
    return {"ok": True}


@app.patch("/api/proposals/{proposal_id}")
def proposal_edit(proposal_id: int, body: PayloadIn):
    proposal = _proposal(proposal_id)
    if proposal["status"] != "pending":
        raise HTTPException(409, "This item is not waiting for a decision.")
    payload = {**proposal["payload"]}
    incoming = body.payload
    if proposal["kind"] == "slide":
        payload.update(title=str(incoming.get("title", payload["title"])).strip() or payload["title"], body=str(incoming.get("body", payload["body"])))
        if "steps" in incoming:
            payload["steps"] = deck.clean_steps(incoming["steps"])
        title = payload["title"]
    elif proposal["kind"] == "help":
        payload.update(headline=str(incoming.get("headline", payload["headline"])).strip() or payload["headline"], explanation=str(incoming.get("explanation", payload["explanation"])))
        if isinstance(incoming.get("practice"), list) and len(incoming["practice"]) == len(payload["practice"]):
            payload["practice"] = [{**old, **{k: new[k] for k in ("prompt", "options", "correct_index", "explanation") if k in new}} for old, new in zip(payload["practice"], incoming["practice"])]
        title = payload["headline"]
    elif proposal["kind"] == "followup_quiz":
        if isinstance(incoming.get("questions"), list) and len(incoming["questions"]) == len(payload["questions"]):
            payload["questions"] = [{**old, **{k: new[k] for k in ("prompt", "options", "correct_index") if k in new}} for old, new in zip(payload["questions"], incoming["questions"])]
        title = proposal["title"]
    else:
        raise HTTPException(409, "This item can't be edited.")
    db.update("proposals", proposal_id, payload_json=payload, title=title, edited=1)
    return db.get("proposals", proposal_id)


# ---------- teacher: the lesson view ----------

@app.get("/api/lessons/{lesson_id}")
def lesson_view(lesson_id: int):
    lesson = need(db.get("lessons", lesson_id))
    lesson.pop("sim_plan", None)
    course = db.get("courses", lesson["course_id"])
    students = db.q("SELECT * FROM students WHERE course_id = ? ORDER BY name", (course["id"],))
    size = class_size(lesson_id)

    quizzes = db.q("SELECT * FROM quizzes WHERE lesson_id = ? ORDER BY id", (lesson_id,))
    for quiz in quizzes:
        submissions = db.q("SELECT * FROM submissions WHERE quiz_id = ?", (quiz["id"],))
        quiz["submitted"] = len(submissions)
        quiz["expected"] = len(quiz["audience"]) if quiz.get("audience") else len(students)
        graded = [s for s in submissions if s.get("graded")]
        quiz["average"] = round(sum(s["score"] for s in graded) / len(graded), 3) if graded else None
        quiz["stats"] = grader.question_stats(quiz, graded) if graded else None

    misconceptions = db.q("SELECT * FROM misconceptions WHERE lesson_id = ? ORDER BY baseline, id", (lesson_id,))
    links = db.q(
        "SELECT sm.*, s.name FROM student_misconceptions sm JOIN students s ON s.id = sm.student_id JOIN misconceptions m ON m.id = sm.misconception_id WHERE m.lesson_id = ? ORDER BY s.name",
        (lesson_id,),
    )
    for mis in misconceptions:
        mine = [l for l in links if l["misconception_id"] == mis["id"]]
        mis["affected"] = len(mine)
        mis["active"] = [{"id": l["student_id"], "name": l["name"]} for l in mine if l["status"] == "active"]
        mis["mastery"] = round(1 - len(mis["active"]) / max(1, size), 4)

    main = next((z for z in quizzes if z["kind"] == "main"), None)
    scores = {s["student_id"]: s["score"] for s in db.q("SELECT student_id, score FROM submissions WHERE quiz_id = ?", (main["id"],))} if main else {}
    helps = db.q("SELECT id, student_id, misconception_id, round, results_json, chat_json, payload_json FROM help WHERE lesson_id = ?", (lesson_id,))
    roster = []
    for student in students:
        mine = {l["misconception_id"]: l["status"] for l in links if l["student_id"] == student["id"]}
        practice = [h for h in helps if h["student_id"] == student["id"]]
        roster.append({
            "id": student["id"], "name": student["name"], "simulated": bool(student["simulated"]),
            # only simulated students can be opened from the teacher's side; a real student's token stays theirs
            "token": student["token"] if student["simulated"] else None,
            "score": scores.get(student["id"]), "took_quiz": student["id"] in scores, "misconceptions": mine,
            "practice_done": sum(len(h["results"] or {}) for h in practice), "practice_total": sum(len(h["payload"]["practice"]) for h in practice),
            "practice_right": sum(1 for h in practice for r in (h["results"] or {}).values() if r["correct"]),
            "asked_tutor": sum(len(h["chat"] or []) // 2 for h in practice),
        })

    return {
        "lesson": lesson,
        "course": course,
        "class_size": size,
        "slides": lesson_slides(lesson_id),
        "deck": _deck_info(lesson_id),
        "quizzes": quizzes,
        "misconceptions": misconceptions,
        "proposals": db.q("SELECT * FROM proposals WHERE lesson_id = ? ORDER BY round, id", (lesson_id,)),
        "events": db.q("SELECT * FROM events WHERE lesson_id = ? ORDER BY id", (lesson_id,)),
        "students": roster,
        "memory": db.q("SELECT * FROM memory WHERE course_id = ? ORDER BY id DESC LIMIT 60", (course["id"],)),
        "max_rounds": orchestrator.MAX_ROUNDS,
        "model": {"name": llm.model(), **llm.STATS},
    }


def _deck_info(lesson_id: int) -> dict[str, Any]:
    theme, _ = deck.load(lesson_id)
    return {"ratio": round(theme["width"] / theme["height"], 4), "own": not theme.get("house")}


PNG = {"Cache-Control": "private, max-age=3600"}


@app.get("/api/lessons/{lesson_id}/slides/{slide_id}.png")
def slide_image(lesson_id: int, slide_id: int, w: int = 1280, orig: bool = False):
    """A slide as a picture: the teacher's own page, or an added slide drawn in the deck's look.
    `orig` gives the teacher's page exactly as uploaded, without the new page number."""
    slide = need(db.one("SELECT * FROM slides WHERE id = ? AND lesson_id = ?", (slide_id, lesson_id)))
    slides = lesson_slides(lesson_id)
    shown = {**slide, "number": ""} if orig else deck.numbered(lesson_id, slides, slide)
    return Response(deck.slide_png(lesson_id, shown, len(slides), 640 if w <= 640 else 1280), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/proposals/{proposal_id}/preview.png")
def proposal_preview(proposal_id: int):
    """How a drafted slide will look in the deck, before it is approved."""
    proposal = _proposal(proposal_id)
    if proposal["kind"] != "slide":
        raise HTTPException(404, "Only slides have a preview.")
    payload, lesson_id = proposal["payload"], proposal["lesson_id"]
    slides = lesson_slides(lesson_id)
    draft = {"title": payload["title"], "body": payload["body"], "extra": {"steps": payload.get("steps")}, "origin": "agent"}
    # number it as the deck will read once every waiting slide is in
    waiting = db.q("SELECT * FROM proposals WHERE lesson_id = ? AND kind = 'slide' AND status IN ('pending', 'revising') ORDER BY id", (lesson_id,))
    place = lambda p: (p["payload"].get("insert_before") or len(slides) + 1, p["id"])
    if any(p["id"] == proposal_id for p in waiting):
        earlier = sum(1 for p in waiting if place(p) < place(proposal))
        number = deck.page_label(lesson_id, place(proposal)[0] + earlier, len(slides) + len(waiting))
    else:
        number = deck.page_label(lesson_id, place(proposal)[0], len(slides))
    return Response(deck.slide_png(lesson_id, {**draft, "number": number}, len(slides)), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/lessons/{lesson_id}/slides.pdf")
def lesson_pdf(lesson_id: int, original: bool = False):
    """The deck as PDF. Original pages are untouched; approved new slides sit where they belong."""
    need(db.get("lessons", lesson_id))
    slides = lesson_slides(lesson_id)
    if original:
        data = deck.export_pdf(lesson_id, [{**s, "number": ""} for s in slides if s["origin"] != "agent"])
    else:
        data = deck.export_pdf(lesson_id, [deck.numbered(lesson_id, slides, s) for s in slides])
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="lesson-slides.pdf"'})


@app.get("/api/lessons/{lesson_id}/slides.pptx")
def lesson_pptx(lesson_id: int):
    """The same deck for PowerPoint."""
    need(db.get("lessons", lesson_id))
    slides = lesson_slides(lesson_id)
    data = deck.export_pptx(lesson_id, [deck.numbered(lesson_id, slides, s) for s in slides])
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", headers={"Content-Disposition": 'attachment; filename="lesson-slides.pptx"'})


# ---------- curriculum: the loop one level up ----------

@app.get("/api/curriculum")
def curriculum_list():
    programs = db.q("SELECT id, name, status, stats_json, created FROM programs ORDER BY id DESC")
    for program in programs:
        program["findings"] = db.one("SELECT COUNT(*) AS n FROM program_findings WHERE program_id = ?", (program["id"],))["n"]
    return {"programs": programs}


@app.get("/api/curriculum/{program_id}")
def curriculum_view(program_id: int):
    return need(curriculum.view(program_id))


class DecisionIn(BaseModel):
    status: str
    note: str = ""


@app.post("/api/curriculum/findings/{finding_id}")
def curriculum_decide(finding_id: int, body: DecisionIn):
    """The course lead's call on one proposal. Nothing in a curriculum changes without it."""
    finding = need(db.get("program_findings", finding_id))
    if body.status not in ("approved", "dropped", "pending"):
        raise HTTPException(422, "Unknown decision.")
    db.update("program_findings", finding_id, status=body.status, note=body.note.strip()[:500])
    return db.get("program_findings", finding_id)


@app.delete("/api/curriculum/{program_id}")
def curriculum_delete(program_id: int):
    need(db.get("programs", program_id))
    for table in ("program_docs", "program_findings"):
        db.run(f"DELETE FROM {table} WHERE program_id = ?", (program_id,))
    db.run("DELETE FROM programs WHERE id = ?", (program_id,))
    return {"ok": True}


# ---------- students ----------

class JoinIn(BaseModel):
    code: str
    name: str


@app.post("/api/join")
def join(body: JoinIn):
    course = db.one("SELECT * FROM courses WHERE code = ?", (body.code.strip().upper(),))
    if not course:
        raise HTTPException(404, "No class has that code.")
    name = " ".join(body.name.split())[:60]
    if not name:
        raise HTTPException(422, "Enter your name.")
    if db.one("SELECT id FROM students WHERE course_id = ? AND lower(name) = lower(?)", (course["id"], name)):
        raise HTTPException(409, "Someone in this class already uses that name. Add your last name or an initial.")
    token = secrets.token_urlsafe(18)
    db.insert("students", course_id=course["id"], name=name, simulated=0, token=token)
    return {"token": token}


def _visible_quizzes(lesson_id: int, student_id: int) -> list[dict[str, Any]]:
    quizzes = db.q("SELECT * FROM quizzes WHERE lesson_id = ? AND status != 'draft' ORDER BY id", (lesson_id,))
    return [z for z in quizzes if not z.get("audience") or student_id in z["audience"]]


def _public(student: dict[str, Any]) -> dict[str, Any]:
    return {"id": student["id"], "name": student["name"], "simulated": bool(student["simulated"])}


@app.get("/api/me")
def student_home(x_student_token: str | None = Header(None)):
    student = student_from(x_student_token)
    student_id = student["id"]
    course = db.get("courses", student["course_id"])
    lessons = []
    for lesson in db.q("SELECT id, title, stage FROM lessons WHERE course_id = ? AND stage != 'setup' ORDER BY id DESC", (course["id"],)):
        quizzes = _visible_quizzes(lesson["id"], student_id)
        done = {s["quiz_id"] for s in db.q("SELECT quiz_id FROM submissions WHERE student_id = ?", (student_id,))}
        helps = db.q("SELECT results_json, payload_json FROM help WHERE lesson_id = ? AND student_id = ?", (lesson["id"], student_id))
        lesson["quizzes_open"] = sum(1 for z in quizzes if z["status"] == "open" and z["id"] not in done)
        lesson["help_waiting"] = sum(1 for h in helps if len(h["results"] or {}) < len(h["payload"]["practice"]))
        lessons.append(lesson)
    return {"student": _public(student), "course": {"name": course["name"]}, "lessons": lessons}


@app.get("/api/me/lessons/{lesson_id}")
def student_lesson(lesson_id: int, x_student_token: str | None = Header(None)):
    student = student_from(x_student_token)
    student_id = student["id"]
    lesson = need(db.get("lessons", lesson_id))
    if lesson["course_id"] != student["course_id"]:
        raise HTTPException(404, "Not found")
    quizzes = []
    for quiz in _visible_quizzes(lesson_id, student_id):
        sub = db.one("SELECT * FROM submissions WHERE quiz_id = ? AND student_id = ?", (quiz["id"], student_id))
        questions = []
        for question in quiz["questions"]:
            item = {"id": question["id"], "type": question["type"], "prompt": question["prompt"], "options": question["options"]}
            if sub:  # answers are revealed once the student has submitted
                answer = sub["answers"].get(question["id"])
                item["your_answer"] = answer
                if question["type"] == "mcq":
                    item["correct"] = answer == question["correct_index"]
                    item["correct_index"] = question["correct_index"]
                else:
                    item["correct"] = (sub.get("graded") or {}).get(question["id"], {}).get("correct")
                    item["model_answer"] = question.get("answer", "")
                item["explanation"] = question.get("explanation", "")
            questions.append(item)
        marked = [q for q in questions if q.get("correct") is not None]
        quizzes.append({
            "id": quiz["id"], "kind": quiz["kind"], "round": quiz["round"], "title": quiz["title"], "status": quiz["status"],
            "submitted": bool(sub), "questions": questions,
            "score": (sum(1 for q in marked if q["correct"]), len(questions)) if sub else None,
        })
    helps = []
    for row in db.q("SELECT * FROM help WHERE lesson_id = ? AND student_id = ? ORDER BY round DESC, id", (lesson_id, student_id)):
        mis = db.get("misconceptions", row["misconception_id"])
        link = db.one("SELECT status FROM student_misconceptions WHERE student_id = ? AND misconception_id = ?", (student_id, mis["id"]))
        results = row["results"] or {}
        payload = row["payload"]
        practice = []
        for index, question in enumerate(payload["practice"]):
            item = {"prompt": question["prompt"], "options": question["options"]}
            if str(index) in results:
                item.update(choice=results[str(index)]["choice"], correct=results[str(index)]["correct"], correct_index=question["correct_index"], explanation=question.get("explanation", ""))
            practice.append(item)
        helps.append({
            "id": row["id"], "round": row["round"], "misconception": mis["label"], "status": link["status"] if link else "active",
            "headline": payload["headline"], "explanation": payload["explanation"], "your_answers": payload.get("your_answers", []),
            "practice": practice, "chat": row["chat"] or [],
        })
    return {
        "student": _public(student),
        "lesson": {"id": lesson["id"], "title": lesson["title"], "stage": lesson["stage"]},
        "slides": lesson_slides(lesson_id),
        "deck": _deck_info(lesson_id),
        "quizzes": quizzes,
        "help": helps,
    }


class SubmitIn(BaseModel):
    answers: dict[str, Any]


@app.get("/api/me/lessons/{lesson_id}/slides/{slide_id}.png")
def my_slide_image(lesson_id: int, slide_id: int, x_student_token: str | None = Header(None)):
    student = student_from(x_student_token)
    lesson = need(db.get("lessons", lesson_id))
    if lesson["course_id"] != student["course_id"]:
        raise HTTPException(404, "Not found")
    slide = need(db.one("SELECT * FROM slides WHERE id = ? AND lesson_id = ?", (slide_id, lesson_id)))
    slides = lesson_slides(lesson_id)
    return Response(deck.slide_png(lesson_id, deck.numbered(lesson_id, slides, slide), len(slides)), media_type="image/png", headers=PNG)


@app.post("/api/quizzes/{quiz_id}/submit")
def quiz_submit(quiz_id: int, body: SubmitIn, x_student_token: str | None = Header(None)):
    student = student_from(x_student_token)
    quiz = need(db.get("quizzes", quiz_id))
    lesson = db.get("lessons", quiz["lesson_id"])
    if lesson["course_id"] != student["course_id"] or (quiz.get("audience") and student["id"] not in quiz["audience"]):
        raise HTTPException(404, "Not found")
    if quiz["status"] != "open":
        raise HTTPException(409, "This quiz is closed.")
    if db.one("SELECT id FROM submissions WHERE quiz_id = ? AND student_id = ?", (quiz_id, student["id"])):
        raise HTTPException(409, "You already submitted this quiz.")
    answers = {}
    for question in quiz["questions"]:
        value = body.answers.get(question["id"])
        if question["type"] == "mcq":
            answers[question["id"]] = value if isinstance(value, int) and 0 <= value < len(question["options"]) else None
        else:
            answers[question["id"]] = str(value or "")[: 6000 if question["type"] == "code" else 1000]
    db.insert("submissions", quiz_id=quiz_id, student_id=student["id"], answers_json=answers, created=db.now())
    return {"ok": True}


def _own_help(help_id: int, token: str | None) -> dict[str, Any]:
    student = student_from(token)
    row = db.get("help", help_id)
    if not row or row["student_id"] != student["id"]:
        raise HTTPException(404, "Not found")
    return row


class PracticeIn(BaseModel):
    index: int
    choice: int


@app.post("/api/help/{help_id}/practice")
def help_practice(help_id: int, body: PracticeIn, x_student_token: str | None = Header(None)):
    row = _own_help(help_id, x_student_token)
    practice = row["payload"]["practice"]
    if not 0 <= body.index < len(practice) or not 0 <= body.choice < len(practice[body.index]["options"]):
        raise HTTPException(422, "No such practice question or option.")
    return tutor.practice(help_id, body.index, body.choice)


class AskIn(BaseModel):
    message: str


@app.post("/api/help/{help_id}/ask")
def help_ask(help_id: int, body: AskIn, x_student_token: str | None = Header(None)):
    row = _own_help(help_id, x_student_token)
    if len(row["chat"] or []) >= 60:
        raise HTTPException(429, "That's a long chat. Ask your teacher about the rest.")
    message = body.message.strip()[:600]
    if not message:
        raise HTTPException(422, "Type a question.")
    return {"chat": guard_llm(lambda: tutor.ask(help_id, message))}


# ---------- built front end ----------

DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        target = DIST / path
        if path and target.is_file() and DIST in target.resolve().parents:
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
