# Loopwise — Agentic Teaching Assistant

## What This Is

Loopwise is a web app where a teacher uploads lesson material and a quiz, and a team of AI agents closes the loop after the quiz: it finds the shared misconceptions behind wrong answers, traces each one to the slide that caused it, writes the fix (a new slide, per-student help, a follow-up quiz), waits for the teacher's approval, delivers it, re-tests, and tries a different approach if the fix did not work. Students get an explanation of their own mistake and practice, not just a score.

Source brief: `.planning/brief.pdf` (Track 2: Agentic AI & Autonomous Intelligent Systems).

## Core Value

After one quiz, the teacher sees a measured before/after improvement produced by fixes the agents wrote and the teacher approved in one click.

## Requirements

### Validated

(None yet — ship to validate)

### Active

- [ ] Teacher creates a lesson from a PDF / PPTX / text file; pages become slides
- [ ] Quiz can be imported from any text or file (AI parses it), generated from the material, and edited
- [ ] Students join a class by code, take the quiz; a class of simulated students can answer for demos
- [ ] Grader agent grades and clusters wrong answers into misconception types
- [ ] Curriculum Analyst agent links each misconception to slides and names the gap
- [ ] Content Generator agent writes the missing slide, per-misconception student help with 3 practice questions, and a follow-up quiz
- [ ] Nothing reaches students without teacher approval: approve, edit, send back with a note, or drop
- [ ] Student Tutor agent gives each student help for their own mistake and answers follow-up questions
- [ ] Check: follow-up quiz is measured; unresolved misconceptions get a new approach (max 3 rounds), then are escalated with the list of students
- [ ] Memory: what worked and what did not is stored per class and fed into later fixes
- [ ] Live agent timeline, before/after chart, final report
- [ ] One-click demo lesson (loops, 10 questions, 30 simulated students)

### Out of Scope

- Real accounts and passwords — demo uses role pick and class code; auth adds nothing to the loop
- LMS integrations (Moodle, Classroom) — later
- Vector database — decks are small; lexical retrieval plus the model reading the deck is enough, and the Muse key has no embedding model
- Mobile app — responsive web only

## Context

- Reference only: `~/projects/teachers application copy` (Bena teachers, Flutter + Firebase, has a quiz generator). Not copied.
- LLM: Muse Spark (`muse-spark-1.3`) through the OpenAI-style API at `https://api.meta.ai/v1`, key reused from the comimo project (`MODEL_API_KEY`), kept in `backend/.env` (git-ignored).

## Constraints

- **Tech stack**: Python FastAPI + SQLite backend, React (Vite, TypeScript) front end — matches the brief
- **LLM**: Muse API only — user request
- **Run**: one command starts everything locally

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Own small orchestrator instead of LangGraph/CrewAI | Five agents and a handful of events; a plain event-driven state machine is easier to show and debug | — Pending |
| One metric everywhere: mastery = share of class not holding a misconception | Same number before and after every round | — Pending |
| Simulated students keep hidden misconceptions the agents never see | Makes the demo an honest test of the diagnosis | — Pending |
| Decisions made without questioning the user | User asked for no questions | — Pending |

---
*Last updated: 2026-11-25 after initialization*
