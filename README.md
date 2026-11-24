# Loopwise

An agentic teaching assistant. A teacher uploads slides and a quiz; after the quiz, five AI agents find the misconceptions behind the wrong answers, trace each one to the slide that caused it, write the fix, wait for the teacher's approval, deliver it, re-test the class, and try a different approach if the fix did not work.

Brief: `.planning/brief.pdf`.

## Run it

```sh
cp backend/.env.example backend/.env    # put your Muse key in MODEL_API_KEY
./run.sh                                # http://localhost:8765
```

Needs Python 3.11+ and Node 20+. The first run installs packages and builds the front end. After changing front-end code: `./run.sh --build`.

Students on other devices: `LOOPWISE_TEACHER_KEY=pick-a-key HOST=0.0.0.0 ./run.sh`. Without a key, teacher pages only answer on the computer running Loopwise.

## The 3-minute demo

1. **My classes → Load the demo lesson.** A Python loops deck (10 slides with real gaps), a 10-question quiz and 30 simulated students.
2. **Simulate 30 students answering**, then **Close the quiz and start the agents.** Watch the agents panel and the activity log (about a minute).
3. Read the diagnosis: each misconception, who has it, the slide that caused it. Under each one sits the drafted fix: a new slide and help for those students. Try **Send back with a note** or **Edit** on one, then **Approve all**.
4. **Students** tab → **See their view** on a struggling student: their own wrong answers, the explanation, practice, and the tutor.
5. **Simulate students reading help and answering**, then **Close the follow-up and measure.** One misconception resists the first approach, so round 2 drafts new help with a different one.
6. Approve round 2, simulate, close. The report shows before and after for each misconception and who still needs you.

To demo the upload path instead, use **New lesson** with `samples/loops-lecture.pdf`, then **I have a quiz** with `samples/loops-quiz.txt`.

Simulated students hold hidden misconceptions (`backend/app/sim.py`) that the agents never read; they only see answers. Most students who get help learn; one misconception mostly resists the first approach.

## How it works

```
event                 Orchestrator decides                    agents
quiz closed      ->   grade, diagnose, trace, draft      ->   Grader, Curriculum Analyst, Content Generator
teacher decided  ->   update slides, send help, open quiz ->  Content Generator, Student Tutor
follow-up closed ->   measure; fixed, retry or escalate  ->   Grader, Memory, (Content Generator again)
```

| Agent | Job | File |
|---|---|---|
| Orchestrator | Receives events, picks the next agent, decides resolved / retry / escalate | `agents/orchestrator.py` |
| Grader | Marks answers; groups wrong answers into misconceptions from answer patterns | `agents/grader.py` |
| Curriculum Analyst | Searches the slides, names the gap and the slide numbers | `agents/analyst.py` |
| Content Generator | Writes the slide, student help with 3 practice questions, the follow-up quiz; rewrites from teacher notes | `agents/generator.py` |
| Student Tutor | Builds each student's help from their own wrong answers; answers their questions | `agents/tutor.py` |
| Memory | Stores which approach worked for which misconception; fed into later fixes | `memory` table |

- **Measure:** understanding = share of the class that does not hold a misconception. A fix counts as working when at least 65% of the struggling students recover on the follow-up.
- **Repeat:** up to 3 rounds, each with an approach not tried before; after that the students are handed to the teacher.
- **Human in the loop:** every slide, help note and follow-up quiz waits for approve, edit, send back or drop.
- **Model:** Muse Spark (`muse-spark-1.3`) with strict JSON-schema answers (`backend/app/llm.py`).
- **Stack:** FastAPI + SQLite (`backend/`), React + Vite + TypeScript (`frontend/`).

## Checks

```sh
cd backend && .venv/bin/python -m tests.run_loop   # full demo loop against the real model, throwaway database
```

## Limits

- No accounts: students are identified by a secret link from joining; the teacher side by one shared key.
- Scanned PDFs have no text to read. Images on slides are ignored.
- Written (short-answer) questions are graded by the model; multiple choice is exact.
