import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, LETTERS, api, approachName, download, gapName, pct, type AgentEvent, type LessonView, type Misconception, type Proposal, type Question, type Quiz } from "../api";
import { ActionButton, BeforeAfter, ImprovementChart, Markdown, QuestionCard, QuestionEditor, usePolling } from "../ui";
import { KeyGate, TeacherBar } from "./TeacherHome";

const STEPS = ["Teach", "Quiz", "Diagnose", "Fix", "Check"];
const STEP_OF: Record<string, number> = { setup: 0, quiz_open: 1, analysing: 2, approval: 3, followup_open: 4, checking: 4, done: 5 };

function LoopTrack({ view }: { view: LessonView }) {
  const { stage, round, busy } = view.lesson;
  const current = stage === "analysing" && round > 1 ? 3 : STEP_OF[stage];
  return (
    <div className="track-wrap">
      <ol className="track" aria-label="Where this lesson is in the loop">
        {STEPS.map((step, index) => (
          <li key={step} className={index < current ? "done" : index === current ? `now ${busy ? "busy" : ""}` : ""} aria-current={index === current ? "step" : undefined}>
            <span className="node">{index < current ? "✓" : index + 1}</span>
            <span className="step-name">{step}</span>
          </li>
        ))}
      </ol>
      <span className="round-chip" title="Each round is one fix and one re-test">
        {stage === "done" ? `Closed after ${round} round${round === 1 ? "" : "s"}` : round > 0 ? `Round ${round} of up to ${view.max_rounds}` : "Not started"}
      </span>
    </div>
  );
}

// ---------- the agent log ----------

const AGENT_CLASS: Record<string, string> = {
  Orchestrator: "a-orch",
  Grader: "a-grader",
  "Curriculum Analyst": "a-analyst",
  "Content Generator": "a-gen",
  "Student Tutor": "a-tutor",
  Memory: "a-memory",
  Teacher: "a-teacher",
  "Simulated class": "a-sim",
};

function Timeline({ events, busy, model }: { events: AgentEvent[]; busy: string | null; model: LessonView["model"] }) {
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const count = events.length;
  useEffect(() => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [count, busy]);
  let lastRound = -1;
  return (
    <aside className="log" aria-label="Agent activity">
      <div className="log-head">
        <h2>Agent activity</h2>
        {busy && <span className="live">Live</span>}
      </div>
      <div className="log-body" ref={box}>
        {events.map((event) => {
          const divider = event.round !== lastRound && event.round > 0;
          lastRound = event.round;
          return (
            <div key={event.id}>
              {divider && <div className="log-round">Round {event.round}</div>}
              <div className={`log-item kind-${event.kind} ${AGENT_CLASS[event.agent] ?? ""}`}>
                <div className="log-agent">
                  <span className="dot" />
                  {event.agent}
                  <time>{new Date(event.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>
                </div>
                <p className="log-title" dir="auto">
                  {event.title.replace(/`/g, "")}
                </p>
                {event.detail && <Markdown text={event.detail} className="log-detail" />}
              </div>
            </div>
          );
        })}
        {busy && (
          <div className="log-item working">
            <div className="log-agent">
              <span className="dot pulse" />
              {busy}…
            </div>
          </div>
        )}
        <div ref={end} />
      </div>
      <p className="log-foot" title="An identical request (the demo lesson, run again) is answered from a saved copy. Anything new is a live model call.">
        {model.name}: {model.live} live call{model.live === 1 ? "" : "s"}
        {model.replayed > 0 ? `, ${model.replayed} replayed from cache` : ""} since the server started
      </p>
    </aside>
  );
}

const AGENTS = [
  { name: "Orchestrator", does: "Receives each event and decides which agent runs next" },
  { name: "Grader", does: "Marks answers and groups wrong answers into misconceptions" },
  { name: "Curriculum Analyst", does: "Finds the slide that caused each misconception" },
  { name: "Content Generator", does: "Writes the missing slide, student help and follow-up quiz" },
  { name: "Student Tutor", does: "Gives each student help for their own mistake" },
];

/** Who is doing what right now: the five agents, the active one marked, each with its latest step. */
function AgentBoard({ view }: { view: LessonView }) {
  const events = view.events.filter((e) => e.round === view.lesson.round);
  const latest = [...events].reverse().find((e) => AGENTS.some((a) => a.name === e.agent));
  return (
    <section className="panel next working-panel">
      <h2>{view.lesson.busy}…</h2>
      <p className="muted">This usually takes one to two minutes. Every step is recorded in the activity log.</p>
      <ul className="agents">
        {AGENTS.map((agent) => {
          const last = [...events].reverse().find((e) => e.agent === agent.name);
          const active = latest?.agent === agent.name;
          return (
            <li key={agent.name} className={`${AGENT_CLASS[agent.name]} ${active ? "active" : last ? "seen" : ""}`}>
              <span className={`dot ${active ? "pulse" : ""}`} />
              <div>
                <strong>{agent.name}</strong>
                <span className="agent-does">{agent.does}</span>
                {last && <span className="agent-last" dir="auto">{active ? "Now: " : "Last: "}{last.title.replace(/`/g, "")}</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// ---------- step: add a quiz ----------

function QuizSetup({ view, refresh }: { view: LessonView; refresh: () => Promise<void> }) {
  const lessonId = view.lesson.id;
  const quiz = view.quizzes.find((q) => q.kind === "main");
  const [mode, setMode] = useState<"generate" | "import">("generate");
  const [count, setCount] = useState(8);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [draft, setDraft] = useState<Question[] | null>(null);
  const [title, setTitle] = useState("");
  const loaded = useRef<number | null>(null);
  useEffect(() => {
    if (quiz && loaded.current !== quiz.id) {
      loaded.current = quiz.id;
      setDraft(quiz.questions);
      setTitle(quiz.title);
    }
  }, [quiz]);
  const take = (next: Quiz) => {
    setDraft(next.questions);
    setTitle(next.title);
    return refresh();
  };
  const dirty = quiz && draft && (JSON.stringify(draft) !== JSON.stringify(quiz.questions) || title !== quiz.title);
  const save = async () => take(await api(`/quizzes/${quiz!.id}`, { method: "PUT", json: { title, questions: draft } }));

  return (
    <section className="panel">
      <h2>{quiz ? "Review the quiz" : "Add the quiz"}</h2>
      {!quiz && <p className="muted">{view.slides.length} slides are in. The quiz is what the agents learn from, so wrong options that reflect real mistakes work best.</p>}
      {!quiz && (
        <>
          <div className="seg" role="tablist">
            <button role="tab" aria-selected={mode === "generate"} className={mode === "generate" ? "on" : ""} onClick={() => setMode("generate")}>
              Write one from my slides
            </button>
            <button role="tab" aria-selected={mode === "import"} className={mode === "import" ? "on" : ""} onClick={() => setMode("import")}>
              I have a quiz
            </button>
          </div>
          {mode === "generate" ? (
            <div className="row end">
              <label className="field inline">
                <span>Questions</span>
                <input type="number" min={3} max={15} value={count} onChange={(e) => setCount(Number(e.target.value))} />
              </label>
              <ActionButton working="Writing the quiz (up to a minute)…" onAct={async () => take(await api(`/lessons/${lessonId}/quiz/generate`, { json: { count } }))}>
                Write the quiz
              </ActionButton>
            </div>
          ) : (
            <>
              <p className="muted">Paste it in any layout, or upload the file. Questions, options and the answer key are picked out for you to check.</p>
              <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} dir="auto" placeholder={"1. How many times does range(4) loop?\n   a) 3   b) 4   c) 5\n   Answer: b"} />
              <div className="row">
                <label className="file-pick">
                  <input type="file" accept=".pdf,.pptx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                  {file ? file.name : "Or choose a file"}
                </label>
                <ActionButton
                  working="Reading the quiz…"
                  onAct={async () => {
                    const form = new FormData();
                    if (file) form.set("file", file);
                    form.set("text", text);
                    await take(await api(`/lessons/${lessonId}/quiz/import`, { form }));
                  }}
                >
                  Read my quiz
                </ActionButton>
              </div>
            </>
          )}
        </>
      )}
      {quiz && draft && (
        <>
          <p className="muted">Check every answer key before opening. You can't edit the quiz once students can see it.</p>
          <label className="field">
            <span>Quiz title</span>
            <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} dir="auto" />
          </label>
          <QuestionEditor questions={draft} onChange={setDraft} />
          <div className="row sticky-actions">
            <ActionButton kind="ghost" disabled={!dirty} onAct={save} working="Saving…">
              Save changes
            </ActionButton>
            <ActionButton
              working="Opening…"
              onAct={async () => {
                if (dirty) await save();
                await api(`/quizzes/${quiz.id}/open`, { method: "POST" });
                await refresh();
              }}
            >
              Open quiz for the class
            </ActionButton>
          </div>
        </>
      )}
    </section>
  );
}

// ---------- step: a quiz is open ----------

function QuizOpen({ view, quiz, refresh }: { view: LessonView; quiz: Quiz; refresh: () => Promise<void> }) {
  const followup = quiz.kind === "followup";
  const simulated = view.students.filter((s) => s.simulated).length;
  const helped = new Set(view.students.filter((s) => s.practice_total > 0).map((s) => s.id)).size;
  return (
    <section className="panel next">
      <h2>{followup ? `Follow-up quiz is open (round ${quiz.round})` : "The quiz is open"}</h2>
      <p>
        <strong className="big-num">
          {quiz.submitted} of {quiz.expected || "0"}
        </strong>{" "}
        {quiz.audience ? "students still struggling have answered." : "students have answered."}{" "}
        {followup && helped > 0 && <>{helped} students have personal help and practice waiting.</>}
      </p>
      <p className="muted">
        Students join at <code className="code">{window.location.origin}/join</code> with class code <code className="code">{view.course.code}</code>.
      </p>
      <div className="row">
        <ActionButton
          kind="ghost"
          working="Simulating…"
          onAct={async () => {
            await api(`/quizzes/${quiz.id}/simulate`, { method: "POST" });
            await refresh();
          }}
          title="Simulated students hold hidden misconceptions the agents can't see"
        >
          {simulated ? (followup ? "Simulate students reading help and answering" : `Simulate ${simulated} students answering`) : "Add 30 simulated students and answer"}
        </ActionButton>
        <ActionButton
          disabled={quiz.submitted === 0}
          working="Closing…"
          onAct={async () => {
            await api(`/quizzes/${quiz.id}/close`, { method: "POST" });
            await refresh();
          }}
        >
          {followup ? "Close the follow-up and measure" : "Close the quiz and start the agents"}
        </ActionButton>
      </div>
      {quiz.submitted === 0 && <p className="hint">Closing needs at least one answer.</p>}
    </section>
  );
}

// ---------- diagnosis ----------

function Diagnosis({ view, exclude = [], title = "What the class got wrong, and why" }: { view: LessonView; exclude?: number[]; title?: string }) {
  const main = view.quizzes.find((q) => q.kind === "main")!;
  const number = (qid: string) => main.questions.findIndex((q) => q.id === qid) + 1;
  const list = view.misconceptions.filter((m) => !exclude.includes(m.id));
  if (list.length === 0) return null;
  return (
    <section>
      <h2 className="section-title">{title}</h2>
      <div className="mis-list">
        {list.map((mis) => (
          <MisconceptionCard key={mis.id} mis={mis} view={view} number={number} main={main} />
        ))}
      </div>
    </section>
  );
}

function MisconceptionCard({ mis, view, number, main }: { mis: Misconception; view: LessonView; number: (qid: string) => number; main: Quiz }) {
  const [open, setOpen] = useState(false);
  const status = mis.status === "resolved" ? "Fixed" : mis.status === "escalated" ? "Needs you" : "Open";
  return (
    <article className={`mis status-${mis.status}`}>
      <header>
        <div>
          <h3 dir="auto">{mis.label}</h3>
          <Markdown text={mis.description} className="mis-desc" />
        </div>
        <span className={`pill ${mis.status}`}>{status}</span>
      </header>
      <div className="mis-facts">
        <div>
          <span className="fact-label">Students</span>
          <strong>
            {mis.affected} of {view.class_size}
          </strong>
          {mis.history.length > 0 && <span className="muted"> ({mis.active.length} still)</span>}
        </div>
        <div>
          <span className="fact-label">Seen in</span>
          <span className="chips">
            {[...new Set(mis.signals.map((s) => s.question_id))].map((qid) => (
              <span key={qid} className="chip">
                Q{number(qid)}
              </span>
            ))}
          </span>
        </div>
        {mis.analysis && (
          <div>
            <span className="fact-label">Cause in the slides</span>
            <span className="chips">
              {mis.analysis.slide_positions.map((p) => (
                <span key={p} className="chip on-slide">
                  Slide {p}
                </span>
              ))}
              <span className="gap">{gapName(mis.analysis.gap)}</span>
            </span>
          </div>
        )}
      </div>
      {mis.analysis && (
        <Markdown text={mis.analysis.finding} className="finding" />
      )}
      <div className="mis-measure">
        <div className="measure-nums">
          <span>
            Understood by <strong className="before-num">{pct(mis.baseline)}</strong>
          </span>
          {mis.history.length > 0 && (
            <span>
              now <strong className="after-num">{pct(mis.mastery)}</strong>
            </span>
          )}
        </div>
        <BeforeAfter before={mis.baseline} after={mis.mastery} steps={mis.history.slice(0, -1).map((h) => h.after)} />
        {mis.history.length > 0 && (
          <ul className="rounds">
            {mis.history.map((h) => (
              <li key={h.round} className={h.worked ? "worked" : "missed"}>
                Round {h.round}, {approachName(h.approach).toLowerCase()}: {pct(h.before)} to {pct(h.after)}. {h.fixed} recovered, {h.still} still struggling.{" "}
                <strong>{h.worked ? "Worked." : "Not enough."}</strong>
              </li>
            ))}
          </ul>
        )}
      </div>
      <button className="btn quiet small" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide the evidence" : "Show the evidence"}
      </button>
      {open && (
        <div className="evidence">
          {mis.signals.map((signal, i) => {
            const question = main.questions.find((q) => q.id === signal.question_id);
            if (!question) return null;
            const stat = main.stats?.find((s) => s.id === question.id);
            return (
              <QuestionCard
                key={i}
                number={number(question.id)}
                question={{ ...question, trap_index: signal.option }}
                counts={stat?.option_counts}
                total={stat?.n}
                trapLabel="This misconception"
              />
            );
          })}
          {mis.active.length > 0 && (
            <p className="muted">
              Still struggling: {mis.active.map((s) => s.name).join(", ")}.
            </p>
          )}
        </div>
      )}
    </article>
  );
}

// ---------- approvals ----------

const KIND_NAME: Record<string, string> = { slide: "New slide", help: "Help for students", followup_quiz: "Follow-up quiz", reorder: "Slide order" };

function ProposalCard({ proposal, view, refresh, readOnly }: { proposal: Proposal; view: LessonView; refresh: () => Promise<void>; readOnly: boolean }) {
  const [editing, setEditing] = useState(false);
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<any>(proposal.payload);
  const [showPractice, setShowPractice] = useState(false);
  useEffect(() => {
    if (!editing) setDraft(proposal.payload);
  }, [proposal.payload, editing]);
  const mis = view.misconceptions.find((m) => m.id === proposal.misconception_id);
  const payload = proposal.payload;
  const act = async (path: string, json?: unknown) => {
    await api(`/proposals/${proposal.id}/${path}`, { method: "POST", json });
    await refresh();
  };
  const label = (id: number | undefined) => view.misconceptions.find((m) => m.id === id)?.label;
  const before = payload.insert_before as number;
  const anchor = view.slides.find((s) => s.id === payload.anchor_slide_id);

  return (
    <article className={`proposal p-${proposal.status} k-${proposal.kind}`}>
      <header>
        <span className="kind">{KIND_NAME[proposal.kind]}</span>
        {mis && (
          <span className="for" dir="auto">
            for “{mis.label}”
          </span>
        )}
        <span className="grow" />
        {proposal.revision > 1 && <span className="meta">Rewrite {proposal.revision - 1}</span>}
        {proposal.edited ? <span className="meta">Edited by you</span> : null}
        {proposal.status === "approved" && <span className="pill resolved">Approved</span>}
        {proposal.status === "rejected" && <span className="pill">Dropped</span>}
        {proposal.status === "revising" && <span className="pill marker">Being rewritten…</span>}
      </header>

      {proposal.kind === "slide" &&
        (editing ? (
          <div className="form">
            <label className="field">
              <span>Slide title</span>
              <input type="text" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} dir="auto" />
            </label>
            <label className="field">
              <span>Slide text (markdown)</span>
              <textarea rows={9} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} dir="auto" />
            </label>
          </div>
        ) : (
          <>
            <p className="where">{anchor ? `Goes in before “${anchor.title}”` : `Goes at the end of the deck${before ? "" : ""}`}</p>
            <div className="slide-preview">
              <h4 dir="auto">{payload.title}</h4>
              <Markdown text={payload.body} />
            </div>
          </>
        ))}

      {proposal.kind === "help" &&
        (editing ? (
          <div className="form">
            <label className="field">
              <span>Headline</span>
              <input type="text" value={draft.headline} onChange={(e) => setDraft({ ...draft, headline: e.target.value })} dir="auto" />
            </label>
            <label className="field">
              <span>Explanation (markdown)</span>
              <textarea rows={10} value={draft.explanation} onChange={(e) => setDraft({ ...draft, explanation: e.target.value })} dir="auto" />
            </label>
            <QuestionEditor fixedCount questions={draft.practice.map((q: any, i: number) => ({ ...q, id: `p${i}`, type: "mcq" }))} onChange={(next) => setDraft({ ...draft, practice: next })} />
          </div>
        ) : (
          <>
            <p className="where">
              Goes to {mis ? (proposal.status === "pending" || proposal.status === "revising" ? mis.active.length : "the") : ""} students who made this mistake. Approach:{" "}
              <strong>{approachName(payload.approach)}</strong>. {payload.approach_reason}
            </p>
            <div className="help-preview">
              <h4 dir="auto">{payload.headline}</h4>
              <Markdown text={payload.explanation} />
            </div>
            <button className="btn quiet small" onClick={() => setShowPractice(!showPractice)} aria-expanded={showPractice}>
              {showPractice ? "Hide the 3 practice questions" : "Show the 3 practice questions"}
            </button>
            {showPractice && (
              <div className="q-list">
                {payload.practice.map((q: any, i: number) => (
                  <QuestionCard key={i} number={i + 1} question={{ ...q, id: `p${i}`, type: "mcq" }} />
                ))}
              </div>
            )}
          </>
        ))}

      {proposal.kind === "followup_quiz" &&
        (editing ? (
          <QuestionEditor fixedCount questions={draft.questions} onChange={(next) => setDraft({ ...draft, questions: next })} />
        ) : (
          <>
            <p className="where">
              {payload.questions.length} questions for {payload.audience === "class" ? "the whole class" : "the students still struggling"}. Each one checks a misconception: a student who still
              holds it picks the marked answer.
            </p>
            <div className="q-list">
              {payload.questions.map((q: Question, i: number) => (
                <div key={q.id}>
                  <QuestionCard number={i + 1} question={q} />
                  {label(q.target) && (
                    <p className="checks" dir="auto">
                      Checks: {label(q.target)}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </>
        ))}

      {proposal.kind === "reorder" && (
        <>
          <p className="where" dir="auto">
            {payload.reason}
          </p>
          <ol className="order">
            {payload.order.map((slideId: number) => {
              const slide = view.slides.find((s) => s.id === slideId);
              return <li key={slideId}>{slide ? `${slide.title} (was slide ${slide.position})` : "Slide"}</li>;
            })}
          </ol>
        </>
      )}

      {proposal.teacher_note && proposal.status !== "approved" && <p className="note-back">Your note: {proposal.teacher_note}</p>}

      {!readOnly && proposal.status === "pending" && (
        <footer>
          {editing ? (
            <>
              <ActionButton
                working="Saving…"
                onAct={async () => {
                  await api(`/proposals/${proposal.id}`, { method: "PATCH", json: { payload: draft } });
                  setEditing(false);
                  await refresh();
                }}
              >
                Save edits
              </ActionButton>
              <button className="btn quiet" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </>
          ) : sending ? (
            <div className="send-back">
              <label className="field">
                <span>What should change?</span>
                <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Use a real-life example, and keep it shorter." autoFocus dir="auto" />
              </label>
              <div className="row">
                <ActionButton
                  disabled={!note.trim()}
                  working="Sending…"
                  onAct={async () => {
                    await act("send-back", { note });
                    setSending(false);
                    setNote("");
                  }}
                >
                  Send back for a rewrite
                </ActionButton>
                <button className="btn quiet" onClick={() => setSending(false)}>
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <>
              <ActionButton onAct={() => act("approve")} working="Approving…">
                Approve
              </ActionButton>
              {proposal.kind !== "reorder" && (
                <button className="btn ghost" onClick={() => setEditing(true)}>
                  Edit
                </button>
              )}
              {proposal.kind !== "reorder" && (
                <button className="btn ghost" onClick={() => setSending(true)}>
                  Send back with a note
                </button>
              )}
              {proposal.kind !== "followup_quiz" && (
                <ActionButton kind="quiet" onAct={() => act("drop")}>
                  Drop
                </ActionButton>
              )}
            </>
          )}
        </footer>
      )}
    </article>
  );
}

function Approvals({ view, refresh }: { view: LessonView; refresh: () => Promise<void> }) {
  const round = view.lesson.round;
  const current = view.proposals.filter((p) => p.round === round);
  const pending = current.filter((p) => p.status === "pending");
  const revising = current.some((p) => p.status === "revising");
  const order = ["slide", "help", "followup_quiz", "reorder"];
  const sorted = [...current].sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
  const main = view.quizzes.find((q) => q.kind === "main")!;
  const number = (qid: string) => main.questions.findIndex((q) => q.id === qid) + 1;
  const groups = view.misconceptions.map((mis) => ({ mis, items: sorted.filter((p) => p.misconception_id === mis.id) })).filter((g) => g.items.length > 0);
  const rest = sorted.filter((p) => p.misconception_id === null);
  return (
    <section className="approvals">
      <div className="approvals-head">
        <div>
          <h2>
            {pending.length} item{pending.length === 1 ? "" : "s"} waiting for your decision
          </h2>
          <p className="muted">
            {round === 1 ? "The agents drafted these from the diagnosis." : `Round ${round}: new help with a different approach, for the students the last round didn't reach.`} Nothing is sent until every item
            is approved or dropped.
          </p>
        </div>
        <ActionButton
          disabled={pending.length === 0 || revising}
          working="Approving…"
          onAct={async () => {
            await api(`/lessons/${view.lesson.id}/approve-all`, { method: "POST" });
            await refresh();
          }}
        >
          Approve all {pending.length}
        </ActionButton>
      </div>
      {groups.map(({ mis, items }) => (
        <div key={mis.id} className="fix-group">
          <MisconceptionCard mis={mis} view={view} number={number} main={main} />
          <div className="fix-items">
            <p className="fix-label">The fix the agents drafted for this</p>
            {items.map((proposal) => (
              <ProposalCard key={`${proposal.id}-${proposal.revision}`} proposal={proposal} view={view} refresh={refresh} readOnly={false} />
            ))}
          </div>
        </div>
      ))}
      {rest.length > 0 && <h2 className="section-title">For the whole {round === 1 ? "class" : "group"}</h2>}
      {rest.map((proposal) => (
        <ProposalCard key={`${proposal.id}-${proposal.revision}`} proposal={proposal} view={view} refresh={refresh} readOnly={false} />
      ))}
    </section>
  );
}

// ---------- report ----------

function ReportView({ view }: { view: LessonView }) {
  const report = view.lesson.report!;
  const best = report.items.length ? report.items.reduce((a, b) => (b.final - b.baseline > a.final - a.baseline ? b : a)) : null;
  return (
    <section className="panel report">
      <h2>The loop is closed</h2>
      {best && (
        <p className="headline" dir="auto">
          “{best.label}”: understanding went from <span className="before-num">{pct(best.baseline)}</span> to <span className="after-num">{pct(best.final)}</span>, up{" "}
          {Math.round((best.final - best.baseline) * 100)} points.
        </p>
      )}
      <p dir="auto">{report.summary}</p>
      {report.items.length > 0 && <ImprovementChart items={report.items.map((i) => ({ label: i.label, before: i.baseline, after: i.final }))} />}
      <div className="row no-print">
        <ActionButton kind="ghost" working="Preparing…" onAct={() => download(`/lessons/${view.lesson.id}/slides.pptx`, `${view.lesson.title} (updated).pptx`)}>
          Download the updated slides
        </ActionButton>
        <button className="btn ghost" onClick={() => window.print()}>
          Print or save the report
        </button>
      </div>
      {report.items.length > 0 && (
        <table className="report-table">
          <thead>
            <tr>
              <th>Misconception</th>
              <th>Before</th>
              <th>After</th>
              <th>Rounds</th>
              <th>What worked</th>
            </tr>
          </thead>
          <tbody>
            {report.items.map((item) => {
              const worked = item.history.find((h) => h.worked);
              return (
                <tr key={item.id}>
                  <td dir="auto">
                    <strong>{item.label}</strong>
                    {item.slide && <span className="sub">New slide {item.slide.position}: {item.slide.title}</span>}
                  </td>
                  <td className="before-num">{pct(item.baseline)}</td>
                  <td className="after-num">{pct(item.final)}</td>
                  <td>{item.history.length}</td>
                  <td>{worked ? `${approachName(worked.approach)}, round ${worked.round}` : "Nothing yet"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {report.struggling.length > 0 ? (
        <div className="struggling">
          <h3>
            {report.struggling.length} student{report.struggling.length === 1 ? " is" : "s are"} still struggling
          </h3>
          <ul>
            {report.struggling.map((s) => (
              <li key={s.id}>
                <strong>{s.name}</strong>
                <span dir="auto">{s.misconceptions.join("; ")}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        report.items.length > 0 && <p className="notice good">Every student who had a misconception has fixed it.</p>
      )}
    </section>
  );
}

// ---------- tabs ----------

function SlidesTab({ view }: { view: LessonView }) {
  const flagged = new Map<number, string[]>();
  view.misconceptions.forEach((m) => m.analysis?.slide_positions.forEach((p) => flagged.set(p, [...(flagged.get(p) ?? []), m.label])));
  const added = view.slides.filter((s) => s.origin === "agent").length;
  // Analyst slide numbers refer to the original deck: count original slides only.
  let original = 0;
  return (
    <div className="slides">
      <div className="row between">
        <p className="muted">
          {view.slides.length} slides{added > 0 ? `, ${added} added by the agents after your approval (highlighted)` : ""}.
        </p>
        <ActionButton kind="ghost" working="Preparing…" onAct={() => download(`/lessons/${view.lesson.id}/slides.pptx`, `${view.lesson.title}${added ? " (updated)" : ""}.pptx`)}>
          Download as PowerPoint
        </ActionButton>
      </div>
      {view.slides.map((slide) => {
        const isOriginal = slide.origin === "original";
        if (isOriginal) original += 1;
        const causes = isOriginal ? flagged.get(original) : undefined;
        const mis = view.misconceptions.find((m) => m.id === slide.misconception_id);
        return (
          <article key={slide.id} className={`slide ${slide.origin === "agent" ? "agent" : ""} ${causes ? "flagged" : ""}`}>
            <div className="slide-num">{slide.position}</div>
            <div className="slide-main">
              <h3 dir="auto">{slide.title}</h3>
              <Markdown text={slide.body} />
              {slide.origin === "agent" && (
                <p className="slide-note added" dir="auto">
                  Added in round {slide.added_round}
                  {mis ? ` to fix “${mis.label}”` : ""}
                </p>
              )}
              {causes && (
                <p className="slide-note cause" dir="auto">
                  Linked to: {causes.join("; ")}
                </p>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}

function QuizTab({ view }: { view: LessonView }) {
  const quizzes = view.quizzes.filter((q) => q.status !== "draft");
  if (quizzes.length === 0) return <p className="muted">The quiz results show up here once the quiz has been opened.</p>;
  return (
    <div>
      {quizzes.map((quiz) => (
        <section key={quiz.id} className="quiz-block">
          <h3>
            {quiz.title} <span className="meta">{quiz.kind === "main" ? "Main quiz" : `Follow-up, round ${quiz.round}`}</span>
          </h3>
          <p className="muted">
            {quiz.submitted} answered{quiz.average !== null ? `, class average ${pct(quiz.average)}` : quiz.status === "open" ? ". Open now; results appear when it closes" : ""}.
          </p>
          <div className="q-list">
            {quiz.questions.map((question, index) => {
              const stat = quiz.stats?.find((s) => s.id === question.id);
              return (
                <div key={question.id}>
                  <QuestionCard number={index + 1} question={question} counts={stat?.option_counts} total={stat?.n} />
                  {stat && <p className="checks">{pct(stat.correct_rate)} answered correctly</p>}
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function StudentsTab({ view, refresh }: { view: LessonView; refresh: () => Promise<void> }) {
  if (view.students.length === 0)
    return (
      <div className="empty">
        <h2>No students yet</h2>
        <p>
          Students join at <code className="code">{window.location.origin}/join</code> with class code <code className="code">{view.course.code}</code>. For a demo, add a simulated class.
        </p>
        <ActionButton
          onAct={async () => {
            await api(`/courses/${view.course.id}/simulated`, { json: { count: 30 } });
            await refresh();
          }}
        >
          Add 30 simulated students
        </ActionButton>
      </div>
    );
  return (
    <div className="table-scroll">
      <table className="roster">
        <thead>
          <tr>
            <th>Student</th>
            <th>Quiz</th>
            {view.misconceptions.map((m) => (
              <th key={m.id} dir="auto" className="mis-col">
                {m.label}
              </th>
            ))}
            <th>Practice</th>
            <th>
              <span className="sr-only">Open</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {view.students.map((student) => (
            <tr key={student.id}>
              <td>
                {student.name}
                {student.simulated && <span className="sim-tag">simulated</span>}
              </td>
              <td>{student.score !== null && student.score !== undefined ? pct(student.score) : student.took_quiz ? "Submitted" : "—"}</td>
              {view.misconceptions.map((m) => {
                const state = student.misconceptions[String(m.id)];
                return <td key={m.id}>{state === "active" ? <span className="state bad">Struggling</span> : state === "resolved" ? <span className="state good">Fixed</span> : <span className="state none">—</span>}</td>;
              })}
              <td>{student.practice_total ? `${student.practice_right} right of ${student.practice_total}` : "—"}</td>
              <td>
                {student.token ? (
                  <Link to={`/learn/${student.token}/lesson/${view.lesson.id}`} target="_blank" rel="noreferrer">
                    See their view
                  </Link>
                ) : (
                  <span className="meta">Joined by code</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MemoryTab({ view }: { view: LessonView }) {
  if (view.memory.length === 0)
    return <p className="muted">Nothing remembered yet. After each follow-up quiz, the agents save which approach worked for which misconception, and use it for the next fix in this class.</p>;
  return (
    <ul className="memory">
      {view.memory.map((item) => (
        <li key={item.id} className={`mem-${item.kind}`}>
          <strong dir="auto">{item.title}</strong>
          <p dir="auto">{item.content}</p>
          <time>{new Date(item.created * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</time>
        </li>
      ))}
    </ul>
  );
}

// ---------- the page ----------

export default function Lesson() {
  const { id } = useParams();
  const [tab, setTab] = useState("loop");
  const [locked, setLocked] = useState(false);
  const [missing, setMissing] = useState(false);
  const [fast, setFast] = useState(false);
  const { data: view, error, refresh } = usePolling<LessonView>(
    async () => {
      try {
        const next = await api<LessonView>(`/lessons/${id}`);
        setFast(Boolean(next.lesson.busy));
        return next;
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) setLocked(true);
        if (e instanceof ApiError && e.status === 404) setMissing(true);
        throw e;
      }
    },
    fast ? 1000 : 2500,
    [id, locked],
  );

  if (missing)
    return (
      <div className="page">
        <TeacherBar />
        <main className="wrap">
          <div className="empty">
            <h2>This lesson doesn't exist any more</h2>
            <Link to="/teach" className="btn primary">
              Back to my classes
            </Link>
          </div>
        </main>
      </div>
    );
  if (locked && !view)
    return (
      <div className="page">
        <TeacherBar />
        <main className="wrap">
          <KeyGate onDone={() => setLocked(false)} />
        </main>
      </div>
    );
  if (!view)
    return (
      <div className="page">
        <TeacherBar />
        <main className="wrap">{error ? <p className="notice bad">{error}</p> : <p className="muted">Loading the lesson…</p>}</main>
      </div>
    );

  const { lesson } = view;
  const openQuiz = view.quizzes.find((q) => q.status === "open");
  const past = view.proposals.filter((p) => p.round < lesson.round || lesson.stage !== "approval");
  const pendingCount = view.proposals.filter((p) => p.status === "pending" && p.round === lesson.round).length;
  const tabs = [
    ["loop", "The loop"],
    ["slides", `Slides (${view.slides.length})`],
    ["quiz", "Quiz results"],
    ["students", `Students (${view.students.length})`],
    ["memory", `Class memory (${view.memory.length})`],
  ];

  return (
    <div className="page lesson-page">
      <TeacherBar crumb={{ label: lesson.title }} />
      <div className="lesson-head">
        <div className="wrap wide">
          <div className="lesson-title">
            <div>
              <h1 dir="auto">{lesson.title}</h1>
              <p className="muted">
                {view.course.name}, class code <code className="code">{view.course.code}</code>
              </p>
            </div>
            <LoopTrack view={view} />
          </div>
          <nav className="tabs" role="tablist">
            {tabs.map(([key, name]) => (
              <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
                {name}
                {key === "loop" && pendingCount > 0 && lesson.stage === "approval" && <span className="badge">{pendingCount}</span>}
              </button>
            ))}
          </nav>
        </div>
      </div>
      <main className="wrap wide lesson-grid">
        <div className="lesson-main">
          {lesson.error && (
            <div className="notice bad" role="alert">
              <strong>An agent stopped: </strong>
              {lesson.error}
              <ActionButton
                kind="ghost"
                working="Retrying…"
                onAct={async () => {
                  await api(`/lessons/${lesson.id}/retry`, { method: "POST" });
                  await refresh();
                }}
              >
                Run that step again
              </ActionButton>
            </div>
          )}
          {tab === "loop" && (
            <>
              {lesson.stage === "setup" && <QuizSetup view={view} refresh={refresh} />}
              {openQuiz && (lesson.stage === "quiz_open" || lesson.stage === "followup_open") && !lesson.busy && <QuizOpen view={view} quiz={openQuiz} refresh={refresh} />}
              {lesson.busy && <AgentBoard view={view} />}
              {lesson.stage === "done" && lesson.report && <ReportView view={view} />}
              {lesson.stage === "approval" && !lesson.busy && <Approvals view={view} refresh={refresh} />}
              {lesson.stage === "approval" && lesson.busy && view.proposals.some((p) => p.status === "revising") && <Approvals view={view} refresh={refresh} />}
              <Diagnosis
                view={view}
                exclude={lesson.stage === "approval" ? view.proposals.filter((p) => p.round === lesson.round && p.misconception_id !== null).map((p) => p.misconception_id as number) : []}
                title={lesson.stage === "approval" && lesson.round > 1 ? "Already fixed" : undefined}
              />
              {past.length > 0 && (
                <details className="past">
                  <summary>What you approved earlier ({past.length} items)</summary>
                  {past.map((proposal) => (
                    <ProposalCard key={proposal.id} proposal={proposal} view={view} refresh={refresh} readOnly />
                  ))}
                </details>
              )}
            </>
          )}
          {tab === "slides" && <SlidesTab view={view} />}
          {tab === "quiz" && <QuizTab view={view} />}
          {tab === "students" && <StudentsTab view={view} refresh={refresh} />}
          {tab === "memory" && <MemoryTab view={view} />}
        </div>
        <Timeline events={view.events} busy={lesson.busy} model={view.model} />
      </main>
    </div>
  );
}
