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

1. **My classes → Load the demo lesson.** A Python loops deck (10 slides with real gaps), a 10-question quiz and 30 simulated students. If a real lecture is at `samples/giu/queues.pdf` (kept out of the repo), the demo runs on that deck instead, with its own quiz.
2. **Simulate 30 students answering**, then **Close the quiz and start the agents.** The agents panel shows who is working; the log records each step (about 6 seconds, see "Speed" below).
3. Read the diagnosis: each misconception, who has it, and the teacher's own slide that caused it, shown next to the new slide drafted in the deck's look. Help and the follow-up quiz open on a click. Use **Send back with a note** on one item to show a live rewrite (about 10 seconds), then **Approve all**.
4. **Students** tab → **See their view** on a struggling student: their own wrong answers, the explanation, practice, and the tutor (live).
5. **Simulate students reading help and answering**, then **Close the follow-up and measure.** One misconception resists the first approach, so round 2 drafts new help with a different one.
6. Approve round 2, simulate, close. The report shows the before/after chart, who still needs you, what changed in the deck, and **Download the updated slides** (PDF, or PowerPoint).

Other paths worth showing: **New lesson** with `samples/loops-lecture.pdf` and **I have a quiz** with `samples/loops-quiz.txt` (everything live, about 90 seconds for the whole loop); a real student joining at `/join` with the class code; `/how` for the architecture in plain words. A fuller talk track is in `docs/PITCH.md`.

### Speed and the replay cache

Every model answer is saved under a hash of the exact request (`backend/llm_cache/`). An identical request is answered from disk after a 2-second pause instead of calling the model. The demo lesson always sends the same requests, and its saved answers are in the repo, so steps 2, 5 and 6 run in seconds and work without wifi. Anything new is a live call: your own lesson, a real student's answers, a note to rewrite something, the tutor. The activity log's footer shows how many calls were live and how many were replayed.

- Turn it off: `LOOPWISE_CACHE=0 ./run.sh` (the demo's first pass then takes about 40 seconds).
- After changing a prompt, refresh the demo's saved answers: `rm -rf backend/llm_cache && (cd backend && .venv/bin/python -m tests.run_loop)`, then `git add -f backend/llm_cache`.

Simulated students hold hidden misconceptions (`backend/app/sim.py`) that the agents never read; they only see answers. Most students who get help learn; one misconception mostly resists the first approach. So the improvement numbers in the demo show the loop working, not a classroom result.

## Quizzes and assignments, any kind of question

A lesson takes a quiz, an assignment, or both; students answer them as one hand-in with two sections. Sheets can be pasted or uploaded in any layout and are read into three kinds of question: multiple choice, written answer, and code (write a method, a class, a program), each with a model solution the teacher can edit.

- **Marking code:** the Grader traces each different answer against what the question asks, not against the wording of the model solution, and names the mistake in a few words ("pops without putting the items back"). Answers with the same error get the same name, so they group.
- **Diagnosis:** a misconception can be backed by an option letter in one question and a code mistake in another. The evidence shows the code a student wrote.
- **Simulated students** hand in code that goes wrong where their hidden belief bites.
- Follow-up quizzes and practice are multiple choice.

## The curriculum loop

The same idea one level up: instead of one lecture, a whole program. Every document it is given (syllabus, lecture deck, assignment, lab, exam) is read into what it **teaches**, what it **assumes**, and what it **tests**. On one timeline that shows where the curriculum itself breaks: a skill used or tested before it is taught, tested but never taught, taught but never tested, or taught in two courses. The Curriculum Analyst writes each as a finding with one proposal (reorder, add a bridge, move a topic, add an assessment, coordinate two courses) that a course lead approves or drops at `/curriculum`.

```sh
cd backend && .venv/bin/python -m app.curriculum build path/to/manifest.json   # reads every document, then analyses
.venv/bin/python -m app.curriculum analyse 1                                     # analyse again without re-reading
```

The manifest lists courses with a semester and their documents (`kind`: syllabus, lecture, assignment, lab, exam; `order`; `title`; `path`). Paths are read on this computer only; the web API never takes a file path.

Limits: evidence is the documents alone, so findings are about structure, not about how students did. Skills are matched by meaning by the model and can be matched wrongly, so findings need a human check against the source. Where a sheet falls in a semester is estimated from its number. Grades, project marks, survey answers and the lesson loop's misconception data are the next evidence to attach per skill.

## The deck stays the teacher's

An uploaded PDF is kept page for page (PowerPoint too, converted through LibreOffice when it is installed). `backend/app/deck.py` reads a theme from it: the background every page shares, where titles sit, text sizes and colours. A slide the agents add is drawn on that theme, with boxed-cell diagrams for sequences, so it looks like part of the deck. The export puts the original pages back with the new slides in place, and once a slide has been added every page is renumbered (6 / 26) so the deck counts straight through. Pasted text and the built-in demo use Loopwise's own slide look.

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
cd backend
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q          # 6 tests with a scripted model, under a second
.venv/bin/python -m tests.run_loop           # the full demo loop against Muse, throwaway database
```

## Limits

- No accounts: students are identified by a secret link from joining; the teacher side by one shared key.
- Scanned PDFs have no text to read. The agents read slide text, not pictures; pictures still show and export as they are.
- New slides match a deck's background, fonts sizes and colours, not its exact typeface. Diagrams are rows of boxes with pointers; other drawings are not generated.
- Saved demo answers in the repo are for the built-in lesson. A real deck's answers are saved on first run on your machine.
- Written and code answers are marked by the model reading the code; nothing is compiled or run. Multiple choice is exact.
