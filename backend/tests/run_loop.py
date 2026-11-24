"""End-to-end run of the demo loop against the real model, with a throwaway database.

    backend/.venv/bin/python -m tests.run_loop        (from backend/)
"""
import os
import tempfile
import time

os.environ["LOOPWISE_DATA"] = tempfile.mkdtemp(prefix="loopwise-")
os.environ["LOOPWISE_TEACHER_KEY"] = "test-key"

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.agents import orchestrator  # noqa: E402
from app.main import app  # noqa: E402

orchestrator.SYNC = True
client = TestClient(app, headers={"X-Teacher-Key": "test-key"})


def ok(response):
    assert response.status_code == 200, (response.status_code, response.text)
    return response.json()


def show(lesson_id, since):
    view = ok(client.get(f"/api/lessons/{lesson_id}"))
    for event in view["events"][since:]:
        print(f"  [{event['agent']}] {event['title']}\n      {event['detail']}")
    return view, len(view["events"])


start = time.time()
lesson_id = ok(client.post("/api/demo"))["lesson_id"]
view, seen = show(lesson_id, 0)
main = view["quizzes"][0]
print("simulate:", ok(client.post(f"/api/quizzes/{main['id']}/simulate")))
ok(client.post(f"/api/quizzes/{main['id']}/close"))
view, seen = show(lesson_id, seen)
assert not view["lesson"]["error"], view["lesson"]["error"]
print(f"\n== stage {view['lesson']['stage']} after {time.time() - start:.0f}s; proposals:")
for p in view["proposals"]:
    print(f"  - [{p['kind']}] {p['title']}")
    if p["kind"] == "slide":
        print("      before slide", p["payload"]["insert_before"], "|", p["payload"]["body"][:300].replace("\n", " / "))
    if p["kind"] == "help":
        print("     ", p["payload"]["approach"], "|", p["payload"]["explanation"][:300].replace("\n", " / "))
    if p["kind"] == "followup_quiz":
        for q in p["payload"]["questions"]:
            print("      Q:", q["prompt"][:110].replace("\n", " / "), "| opts", q["options"], "| correct", q["correct_index"], "trap", q.get("trap_index"), "target", q.get("target"))

while view["lesson"]["stage"] == "approval":
    ok(client.post(f"/api/lessons/{lesson_id}/approve-all"))
    view, seen = show(lesson_id, seen)
    follow = [z for z in view["quizzes"] if z["kind"] == "followup"][-1]
    print("simulate follow-up:", ok(client.post(f"/api/quizzes/{follow['id']}/simulate")))
    ok(client.post(f"/api/quizzes/{follow['id']}/close"))
    view, seen = show(lesson_id, seen)
    assert not view["lesson"]["error"], view["lesson"]["error"]
    print(f"\n== stage {view['lesson']['stage']}, round {view['lesson']['round']} after {time.time() - start:.0f}s")

print("\nREPORT:", view["lesson"]["report"]["summary"])
for item in view["lesson"]["report"]["items"]:
    print(f"  {item['label']}: {item['baseline']:.0%} -> {item['final']:.0%} [{item['status']}] still: {item['still']}")
student = next(s for s in view["students"] if s["practice_total"])
H = {"X-Student-Token": student["token"]}
assert client.get(f"/api/me/lessons/{lesson_id}").status_code == 401
print("\nstudent view keys:", list(ok(client.get(f"/api/me/lessons/{lesson_id}", headers=H)).keys()))
helps = db.q("SELECT id FROM help WHERE student_id = ?", (student["id"],))
print("tutor:", ok(client.post(f"/api/help/{helps[0]['id']}/ask", json={"message": "I still don't get it, can you explain another way?"}, headers=H))["chat"][-1]["text"])
