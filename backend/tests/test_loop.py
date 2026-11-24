"""The loop with a scripted model: fast checks of the orchestration, grading, approvals and access rules.

    backend/.venv/bin/python -m pytest tests -q        (from backend/)
"""
import pytest
from fastapi.testclient import TestClient

from app import db, ingest, llm
from app.agents import orchestrator
from app.agents.common import normalise_questions
from app.main import app

orchestrator.SYNC = True
T = {"X-Teacher-Key": "test-key"}


def mcq(prompt, trap=1):
    return {"prompt": prompt, "options": ["right", "trap", "other", "other2"], "correct_index": 0, "trap_index": trap, "explanation": "because"}


def scripted(system, user, schema, name="answer", **_):
    """Stands in for the model: answers each agent's call by its schema name."""
    if name == "misconceptions":
        return {"misconceptions": [
            {"key": "range_inclusive", "label": "range includes its stop value", "description": "d", "reasoning": "r",
             "signals": [{"question_id": q, "answer": a} for q, a in [("q2", "C"), ("q4", "C"), ("q7", "B")]]},
            {"key": "while_limit", "label": "while never passes its limit", "description": "d", "reasoning": "r",
             "signals": [{"question_id": "q6", "answer": "A"}, {"question_id": "q9", "answer": "B"}]},
            {"key": "bogus", "label": "points at a correct answer", "description": "d", "reasoning": "r", "signals": [{"question_id": "q1", "answer": "A"}]},
        ]}
    if name == "curriculum_analysis":
        return {"analyses": [
            {"key": "range_inclusive", "gap": "ambiguous_wording", "slide_positions": [4, 5, 99], "finding": "Slide 5 is unclear.", "insert_before": 6, "fix_direction": "Say stop is excluded."},
            {"key": "while_limit", "gap": "missing_explanation", "slide_positions": [6], "finding": "Never explained.", "insert_before": 7, "fix_direction": "Check happens at the top."},
        ], "order": [], "order_reason": ""}
    if name == "fix":
        approach = schema["properties"]["approach"]["enum"][0]
        fix = {"approach": approach, "approach_reason": "why", "help": {"headline": "Headline", "explanation": "Explanation", "practice": [mcq("p1"), mcq("p2"), mcq("p3")]},
               "followup": [mcq(f"follow {i}") for i in range(5)]}
        if "slide" in schema["properties"]:
            fix["slide"] = {"title": "New slide", "body": "Body"}
        return fix
    if name == "slide":
        return {"title": "Rewritten slide", "body": "Shorter body"}
    raise AssertionError(f"unexpected model call: {name}")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", scripted)
    monkeypatch.setattr(llm, "ask_text", lambda *a, **k: "Summary.")
    return TestClient(app, headers=T)


def view(client, lesson_id):
    return client.get(f"/api/lessons/{lesson_id}").json()


def start(client):
    lesson_id = client.post("/api/demo").json()["lesson_id"]
    quiz = view(client, lesson_id)["quizzes"][0]
    assert client.post(f"/api/quizzes/{quiz['id']}/simulate").json()["submitted"] == 30
    assert client.post(f"/api/quizzes/{quiz['id']}/close").status_code == 200
    return lesson_id


def test_full_loop_retries_the_stubborn_misconception(client):
    lesson_id = start(client)
    v = view(client, lesson_id)
    assert v["lesson"]["stage"] == "approval" and v["lesson"]["round"] == 1
    labels = {m["label"]: m for m in v["misconceptions"]}
    assert set(labels) == {"range includes its stop value", "while never passes its limit"}  # the bogus one is dropped
    assert labels["range includes its stop value"]["affected"] == 18
    assert labels["range includes its stop value"]["analysis"]["slide_positions"] == [4, 5]  # slide 99 doesn't exist
    kinds = sorted(p["kind"] for p in v["proposals"])
    assert kinds == ["followup_quiz", "help", "help", "slide", "slide"]
    assert not client.get(f"/api/lessons/{lesson_id}").json()["quizzes"][1:], "no follow-up before approval"

    assert client.post(f"/api/lessons/{lesson_id}/approve-all").status_code == 200
    v = view(client, lesson_id)
    assert v["lesson"]["stage"] == "followup_open"
    assert len(v["slides"]) == 12 and sum(s["origin"] == "agent" for s in v["slides"]) == 2
    assert [s["position"] for s in v["slides"]] == list(range(1, 13))
    follow = v["quizzes"][-1]
    assert follow["kind"] == "followup" and follow["audience"] is None

    client.post(f"/api/quizzes/{follow['id']}/simulate")
    client.post(f"/api/quizzes/{follow['id']}/close")
    v = view(client, lesson_id)
    by = {m["label"]: m for m in v["misconceptions"]}
    assert by["range includes its stop value"]["status"] == "resolved"
    assert by["while never passes its limit"]["status"] == "open"  # the stubborn one
    assert v["lesson"]["round"] == 2 and v["lesson"]["stage"] == "approval"
    round2 = [p for p in v["proposals"] if p["round"] == 2]
    assert sorted(p["kind"] for p in round2) == ["followup_quiz", "help"]
    first_approach = by["while never passes its limit"]["history"][0]["approach"]
    assert next(p for p in round2 if p["kind"] == "help")["payload"]["approach"] != first_approach
    assert any(m["kind"] == "approach_result" for m in v["memory"])

    client.post(f"/api/lessons/{lesson_id}/approve-all")
    v = view(client, lesson_id)
    follow = v["quizzes"][-1]
    assert follow["audience"] and len(follow["audience"]) < 30  # only the students still struggling
    client.post(f"/api/quizzes/{follow['id']}/simulate")
    client.post(f"/api/quizzes/{follow['id']}/close")
    v = view(client, lesson_id)
    assert v["lesson"]["stage"] == "done"
    report = v["lesson"]["report"]
    assert all(item["final"] > item["baseline"] for item in report["items"])
    assert client.get(f"/api/lessons/{lesson_id}/slides.pptx").content[:2] == b"PK"


def test_nothing_is_delivered_until_every_item_is_decided(client):
    lesson_id = start(client)
    v = view(client, lesson_id)
    slide = next(p for p in v["proposals"] if p["kind"] == "slide")
    quiz = next(p for p in v["proposals"] if p["kind"] == "followup_quiz")
    assert client.post(f"/api/proposals/{quiz['id']}/drop").status_code == 409  # the check can't be skipped
    assert client.post(f"/api/proposals/{slide['id']}/send-back", json={"note": "shorter"}).status_code == 200
    v = view(client, lesson_id)
    rewritten = next(p for p in v["proposals"] if p["id"] == slide["id"])
    assert rewritten["title"] == "Rewritten slide" and rewritten["revision"] == 2 and rewritten["status"] == "pending"
    assert client.patch(f"/api/proposals/{slide['id']}", json={"payload": {"title": "Teacher's title"}}).json()["edited"] == 1
    for p in v["proposals"]:
        if p["id"] != slide["id"]:
            client.post(f"/api/proposals/{p['id']}/{'drop' if p['kind'] == 'help' else 'approve'}")
    assert view(client, lesson_id)["lesson"]["stage"] == "approval"  # one item still waiting
    assert db.one("SELECT COUNT(*) AS n FROM help WHERE lesson_id = ?", (lesson_id,))["n"] == 0
    client.post(f"/api/proposals/{slide['id']}/approve")
    v = view(client, lesson_id)
    assert v["lesson"]["stage"] == "followup_open"
    assert any(s["title"] == "Teacher's title" for s in v["slides"])
    assert db.one("SELECT COUNT(*) AS n FROM help WHERE lesson_id = ?", (lesson_id,))["n"] == 0  # dropped help is never sent


def test_students_only_reach_their_own_work(client):
    lesson_id = start(client)
    client.post(f"/api/lessons/{lesson_id}/approve-all")
    v = view(client, lesson_id)
    code = v["course"]["code"]
    anon = TestClient(app)
    assert anon.get("/api/teacher").status_code == 401
    assert anon.get(f"/api/lessons/{lesson_id}").status_code == 401
    token = anon.post("/api/join", json={"code": code, "name": "Real Student"}).json()["token"]
    assert anon.post("/api/join", json={"code": code, "name": "real student"}).status_code == 409
    mine = {"X-Student-Token": token}
    page = anon.get(f"/api/me/lessons/{lesson_id}", headers=mine).json()
    assert all("correct_index" not in q for z in page["quizzes"] for q in z["questions"]), "answers stay hidden until submitted"
    someone_elses = db.one("SELECT id FROM help WHERE lesson_id = ?", (lesson_id,))["id"]
    assert anon.post(f"/api/help/{someone_elses}/practice", json={"index": 0, "choice": 0}, headers=mine).status_code == 404
    assert anon.post(f"/api/help/{someone_elses}/practice", json={"index": 0, "choice": 0}).status_code == 401
    roster = {s["name"]: s for s in v["students"]}
    assert view(client, lesson_id)["students"][0]["token"]  # simulated students can be opened by the teacher
    assert next(s for s in view(client, lesson_id)["students"] if s["name"] == "Real Student")["token"] is None
    follow = page["quizzes"][-1]
    answers = {q["id"]: 0 for q in follow["questions"]}
    assert anon.post(f"/api/quizzes/{follow['id']}/submit", json={"answers": answers}, headers=mine).status_code == 200
    assert anon.post(f"/api/quizzes/{follow['id']}/submit", json={"answers": answers}, headers=mine).status_code == 409
    assert roster


def test_practice_counts_the_first_answer_only(client):
    lesson_id = start(client)
    client.post(f"/api/lessons/{lesson_id}/approve-all")
    student = next(s for s in view(client, lesson_id)["students"] if s["practice_total"])
    mine = {"X-Student-Token": student["token"]}
    row = db.one("SELECT * FROM help WHERE student_id = ?", (student["id"],))
    right = row["payload"]["practice"][0]["correct_index"]
    wrong = (right + 1) % 4
    anon = TestClient(app)
    assert anon.post(f"/api/help/{row['id']}/practice", json={"index": 0, "choice": wrong}, headers=mine).json()["correct"] is False
    assert anon.post(f"/api/help/{row['id']}/practice", json={"index": 0, "choice": right}, headers=mine).json()["correct"] is False
    assert anon.post(f"/api/help/{row['id']}/practice", json={"index": 0, "choice": 9}, headers=mine).status_code == 422


def test_text_becomes_slides_and_search_finds_them():
    slides = ingest.from_text("# Fractions\nA fraction is a part of a whole.\n\n# Adding\nAdd the numerators when denominators match.")
    assert [s["title"] for s in slides] == ["Fractions", "Adding"]
    hits = ingest.search([{**s, "position": i} for i, s in enumerate(slides, 1)], "adding numerators")
    assert hits[0]["position"] == 2


def test_questions_are_normalised():
    out = normalise_questions([
        {"prompt": " Pick ", "options": ["a", "b"], "correct_index": 7},
        {"prompt": "Explain", "options": [], "answer": "because"},
        {"prompt": ""},
    ])
    assert [q["type"] for q in out] == ["mcq", "short"]
    assert out[0]["correct_index"] == 0 and out[0]["prompt"] == "Pick"
