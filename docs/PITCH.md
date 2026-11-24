# Pitch notes

## One sentence

Teachers upload their material and quizzes; after each quiz, AI agents find the misconceptions, link them to the slide that caused them, write and deliver the fix with the teacher's approval, and check whether it worked.

## Talk track (3 minutes)

| Time | Show | Say |
|---|---|---|
| 0:00 | Landing page | A grade tells you who got it wrong. It doesn't tell you why, or what to change. Fixing that takes time teachers don't have, so the same gaps repeat every term. |
| 0:20 | Load the demo lesson, simulate, close the quiz | A loops lecture and a 10-question quiz. Thirty students answer. I close the quiz, and that event starts the agents. |
| 0:40 | Agents panel and activity log | The Grader looks at which wrong answers go together. The Analyst searches the slides. The Generator writes the fix. Each step is logged. |
| 1:00 | First misconception card | Eighteen of thirty think `range` includes its stop value. The cause: slide 5 says "counts from start to stop" and never shows the output. That is a specific belief and a specific slide, not "weak on loops". |
| 1:25 | The drafted slide and help; send one back with a note; approve all | It wrote the missing slide and help for those students. Nothing goes out without me. I can edit, or send it back with a note, and it rewrites. Approve all. |
| 1:50 | Student view | This student sees their own wrong answers, why that reasoning breaks, three practice questions, and a tutor. A different mistake gets different help. |
| 2:10 | Simulate, close the follow-up | Now it checks its own work. Range went from 40% to above 80%. The while-loop fix didn't land, so it tries a different approach for just those students, and tells me why it picked it. |
| 2:35 | Approve round 2, close, report | Second approach worked. The report: before and after for each idea, the students who still need me by name, and the updated slides to download. |
| 2:50 | Class memory tab | It remembers what worked for this class, and the next fix starts from that. |

## Questions judges ask

**Is this agentic or a pipeline?** The Orchestrator reacts to events (quiz closed, teacher decided, follow-up closed) and chooses the next step from the state: resolved, retry with a new approach, or hand to the teacher. The retry uses the measured result and class memory to pick an approach it has not tried. It acts (writes slides, sends help, opens quizzes), checks, and repeats.

**Is the demo live?** Requests the model has seen before are replayed from a local cache so the demo survives bad wifi; the log footer shows the count. Anything new is live: send a draft back with a note, ask the tutor something, or upload a different lesson to show it.

**Are the improvement numbers real?** No. The class is simulated, with learning rates we set, and the app says so. What is real: the agents never see the hidden misconceptions, only answers, and they recover them. A classroom pilot is the next step.

**What stops it sending something wrong to students?** Every slide, help note and quiz waits for the teacher: approve, edit, send back, or drop. The follow-up quiz can't be dropped, because it is how the fix is checked.

**What if the model is wrong about a misconception?** Each one shows its evidence: the questions, the answer counts, the students. Signals pointing at a correct answer are rejected in code, and patterns held by fewer than 8% of the class are dropped as slips.

**Why not LangGraph or CrewAI?** Five agents and four events fit in a 200-line state machine that is easy to read and debug. The agents are separate modules with one job each, so moving to a framework later is a wrapper, not a rewrite.

**What about languages?** The agents write in the language of the material. An Arabic fractions lesson ran through the full loop in testing.

## Known limits

- No accounts yet: a class code and a private link for students, one shared key for teachers.
- Scanned PDFs and images on slides are not read.
- Tested with simulated classes and one hand-driven student, not a real classroom.
