import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api, approachName, download, gapName, pct, type AgentEvent, type LessonView, type Misconception, type Proposal, type Question, type Quiz, type Slide } from "../api";
import { ActionButton, ImprovementChart, Markdown, QuestionCard, QuestionEditor, SlideImg, usePolling } from "../ui";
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

// ---------- small pieces ----------

const slidePath = (view: LessonView, slide: Slide, small = false) => `/lessons/${view.lesson.id}/slides/${slide.id}.png${small ? "?w=640" : ""}`;
/** The Analyst numbers slides as they were when the quiz closed: the teacher's own deck. */
const originalAt = (view: LessonView, position: number) => view.slides.filter((s) => s.origin !== "agent")[position - 1];
const stamp = (value: unknown) => {
  const text = JSON.stringify(value);
  let hash = 0;
  for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) | 0;
  return hash;
};

const AGENTS = ["Orchestrator", "Grader", "Curriculum Analyst", "Content Generator", "Student Tutor"];

/** Who is working right now: five agents in a row, the active one lit, and its current step. */
function AgentStrip({ view }: { view: LessonView }) {
  const events = view.events.filter((e) => e.round === view.lesson.round);
  const latest = [...events].reverse().find((e) => AGENTS.includes(e.agent));
  return (
    <section className="panel next working-panel">
      <h2>{view.lesson.busy}…</h2>
      <ol className="agent-row">
        {AGENTS.map((name) => (
          <li key={name} className={`${AGENT_CLASS[name]} ${latest?.agent === name ? "active" : events.some((e) => e.agent === name) ? "seen" : ""}`}>
            <span className={`dot ${latest?.agent === name ? "pulse" : ""}`} />
            {name}
          </li>
        ))}
      </ol>
      {latest && (
        <p className="now-line" dir="auto">
          {latest.title.replace(/`/g, "")}
        </p>
      )}
    </section>
  );
}

// ---------- step: a quiz is open ----------

function QuizOpen({ view, quiz, refresh }: { view: LessonView; quiz: Quiz; refresh: () => Promise<void> }) {
  const followup = quiz.kind === "followup";
  const simulated = view.students.filter((s) => s.simulated).length;
  const share = quiz.expected ? quiz.submitted / quiz.expected : 0;
  return (
    <section className="panel next quiz-open">
      <div className="qo-count" style={{ ["--share" as string]: share }}>
        <strong className="big-num">
          {quiz.submitted} of {quiz.expected || "0"}
        </strong>
        <span>answered</span>
      </div>
      <div className="qo-body">
        <h2>{followup ? `Follow-up quiz is open (round ${quiz.round})` : "The quiz is open"}</h2>
        <p className="muted">
          Join at <code className="code">{window.location.host}/join</code> with code <code className="code">{view.course.code}</code>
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
      </div>
    </section>
  );
}

// ---------- a misconception ----------

function MisHead({ mis, view }: { mis: Misconception; view: LessonView }) {
  const status = mis.status === "resolved" ? "Fixed" : mis.status === "escalated" ? "Needs you" : "Open";
  return (
    <header className="fx-head">
      <div className="fx-count" title="Students whose answers show this mistake">
        <strong>{mis.affected}</strong>
        <span>of {view.class_size}</span>
      </div>
      <div className="fx-what">
        <h3 dir="auto">{mis.label}</h3>
        {mis.analysis && (
          <p className="fx-why" dir="auto">
            {mis.analysis.finding.replace(/`/g, "")}
          </p>
        )}
      </div>
      {mis.history.length > 0 ? (
        <div className="fx-move">
          <span className="before-num">{pct(mis.baseline)}</span>
          <span aria-hidden="true">→</span>
          <span className="after-num">{pct(mis.mastery)}</span>
          <span className={`pill ${mis.status}`}>{status}</span>
        </div>
      ) : (
        <span className={`pill ${mis.status}`}>{status}</span>
      )}
    </header>
  );
}

function MisDetails({ mis, view }: { mis: Misconception; view: LessonView }) {
  const main = view.quizzes.find((q) => q.kind === "main")!;
  const number = (qid: string) => main.questions.findIndex((q) => q.id === qid) + 1;
  return (
    <details className="fx-more">
      <summary>Evidence</summary>
      <p dir="auto">{mis.description}</p>
      {mis.history.length > 0 && (
        <ul className="rounds">
          {mis.history.map((h) => (
            <li key={h.round} className={h.worked ? "worked" : "missed"}>
              Round {h.round}, {approachName(h.approach).toLowerCase()}: {pct(h.before)} to {pct(h.after)}. <strong>{h.worked ? "Worked." : "Not enough."}</strong>
            </li>
          ))}
        </ul>
      )}
      {mis.signals.map((signal, i) => {
        const question = main.questions.find((q) => q.id === signal.question_id);
        if (!question) return null;
        const stat = main.stats?.find((s) => s.id === question.id);
        const wrong = stat?.wrong_answers?.find((w) => w.text === signal.text);
        return (
          <QuestionCard
            key={i}
            number={number(question.id)}
            question={{ ...question, trap_index: signal.option }}
            counts={stat?.option_counts}
            total={stat?.n}
            trapLabel="This mistake"
            mistake={signal.text ? { label: signal.text, example: signal.example ?? wrong?.example, count: wrong?.count } : undefined}
          />
        );
      })}
      {mis.active.length > 0 && <p className="muted">Still struggling: {mis.active.map((s) => s.name).join(", ")}.</p>}
    </details>
  );
}

/** The slide that caused the mistake, as the teacher made it. */
function BlamedSlide({ mis, view }: { mis: Misconception; view: LessonView }) {
  const position = mis.analysis?.slide_positions[0];
  const slide = position ? originalAt(view, position) : undefined;
  if (!slide) return null;
  const others = mis.analysis!.slide_positions.slice(1);
  return (
    <figure className="fx-fig">
      <SlideImg path={`${slidePath(view, slide)}?orig=1`} alt={`Your slide ${position}`} ratio={view.deck.ratio} />
      <figcaption>
        <strong>Your slide {position}</strong>
        <span>
          {gapName(mis.analysis!.gap)}
          {others.length > 0 ? `. Also slide${others.length > 1 ? "s" : ""} ${others.join(", ")}` : ""}
        </span>
      </figcaption>
    </figure>
  );
}

/** Misconceptions outside the approval step: what was found and where it stands. */
function Diagnosis({ view, exclude = [], title = "What the class got wrong", compact = false }: { view: LessonView; exclude?: number[]; title?: string; compact?: boolean }) {
  const list = view.misconceptions.filter((m) => !exclude.includes(m.id));
  if (list.length === 0) return null;
  return (
    <section>
      <h2 className="section-title">{title}</h2>
      {list.map((mis) => {
        const added = view.slides.find((s) => s.origin === "agent" && s.misconception_id === mis.id);
        return (
          <article key={mis.id} className={`fx status-${mis.status}`}>
            <MisHead mis={mis} view={view} />
            <div className="fx-slides" hidden={compact}>
              <BlamedSlide mis={mis} view={view} />
              {added && (
                <>
                  <span className="fx-arrow" aria-hidden="true">→</span>
                  <figure className="fx-fig new">
                    <SlideImg path={slidePath(view, added)} alt={`New slide ${added.position}`} ratio={view.deck.ratio} />
                    <figcaption>
                      <strong>New slide {added.position}</strong>
                      <span>Added after your approval</span>
                    </figcaption>
                  </figure>
                </>
              )}
            </div>
            <MisDetails mis={mis} view={view} />
          </article>
        );
      })}
    </section>
  );
}

// ---------- approvals ----------

const KIND_NAME: Record<string, string> = { slide: "New slide", help: "Help for students", followup_quiz: "Follow-up quiz", reorder: "Slide order" };

function ProposalItem({ proposal, view, refresh, readOnly }: { proposal: Proposal; view: LessonView; refresh: () => Promise<void>; readOnly: boolean }) {
  const [editing, setEditing] = useState(false);
  const [sending, setSending] = useState(false);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<any>(proposal.payload);
  useEffect(() => {
    if (!editing) setDraft(proposal.payload);
  }, [proposal.payload, editing]);
  const mis = view.misconceptions.find((m) => m.id === proposal.misconception_id);
  const payload = proposal.payload;
  const pending = proposal.status === "pending" && !readOnly;
  const act = async (path: string, json?: unknown) => {
    await api(`/proposals/${proposal.id}/${path}`, { method: "POST", json });
    await refresh();
  };
  const label = (id: number | undefined) => view.misconceptions.find((m) => m.id === id)?.label;
  const anchor = view.slides.find((s) => s.id === payload.anchor_slide_id);
  const isSlide = proposal.kind === "slide";
  const summary =
    proposal.kind === "help"
      ? `${mis && pending ? `${mis.active.length} students · ` : ""}${approachName(payload.approach)} · 3 practice questions`
      : proposal.kind === "followup_quiz"
        ? `${payload.questions.length} questions · ${payload.audience === "class" ? "whole class" : "students still struggling"}`
        : proposal.kind === "reorder"
          ? "A new order for your slides"
          : "";

  const state = (
    <>
      {proposal.revision > 1 && <span className="meta">Rewrite {proposal.revision - 1}</span>}
      {proposal.edited ? <span className="meta">Edited by you</span> : null}
      {proposal.status === "approved" && <span className="pill resolved">Approved</span>}
      {proposal.status === "rejected" && <span className="pill">Dropped</span>}
      {proposal.status === "revising" && <span className="pill marker">Being rewritten…</span>}
    </>
  );

  const actions = pending && (
    <div className="pi-actions">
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
            <button
              className="btn ghost"
              onClick={() => {
                setEditing(true);
                setOpen(true);
              }}
            >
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
    </div>
  );

  if (isSlide)
    return (
      <div className={`pi pi-slide p-${proposal.status}`}>
        {editing ? (
          <div className="form">
            <label className="field">
              <span>Slide title</span>
              <input type="text" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} dir="auto" />
            </label>
            <label className="field">
              <span>Slide text (markdown)</span>
              <textarea rows={6} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} dir="auto" />
            </label>
            {draft.steps?.length > 0 && (
              <label className="check">
                <input type="checkbox" checked onChange={() => setDraft({ ...draft, steps: [] })} /> Keep the diagram
              </label>
            )}
          </div>
        ) : (
          <figure className="fx-fig new">
            <SlideImg path={`/proposals/${proposal.id}/preview.png?v=${proposal.revision}.${stamp(payload)}`} alt={`New slide: ${payload.title}`} ratio={view.deck.ratio} />
            <figcaption>
              <strong>New slide</strong>
              <span>{anchor ? `Goes in before slide ${anchor.position}` : "Goes at the end"}</span>
              {state}
            </figcaption>
          </figure>
        )}
        {proposal.teacher_note && proposal.status !== "approved" && <p className="note-back">Your note: {proposal.teacher_note}</p>}
        {actions}
      </div>
    );

  return (
    <div className={`pi pi-row p-${proposal.status} ${open ? "open" : ""}`}>
      <div className="pi-line">
        <button className="pi-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="caret" aria-hidden="true" />
          <span className="kind">{KIND_NAME[proposal.kind]}</span>
          <span className="pi-title" dir="auto">
            {proposal.kind === "help" ? payload.headline : summary}
          </span>
          {proposal.kind === "help" && <span className="meta">{summary}</span>}
        </button>
        {state}
        {pending && !open && !sending && (
          <ActionButton onAct={() => act("approve")} working="Approving…">
            Approve
          </ActionButton>
        )}
      </div>
      {open && (
        <div className="pi-body">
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
                <div className="help-preview">
                  <h4 dir="auto">{payload.headline}</h4>
                  <Markdown text={payload.explanation} />
                </div>
                <div className="q-list">
                  {payload.practice.map((q: any, i: number) => (
                    <QuestionCard key={i} number={i + 1} question={{ ...q, id: `p${i}`, type: "mcq" }} />
                  ))}
                </div>
              </>
            ))}
          {proposal.kind === "followup_quiz" &&
            (editing ? (
              <QuestionEditor fixedCount questions={draft.questions} onChange={(next) => setDraft({ ...draft, questions: next })} />
            ) : (
              <div className="q-list">
                {payload.questions.map((q: Question, i: number) => (
                  <div key={q.id}>
                    <QuestionCard number={i + 1} question={q} trapLabel="Still has the mistake" />
                    {label(q.target) && (
                      <p className="checks" dir="auto">
                        Checks: {label(q.target)}
                      </p>
                    )}
                  </div>
                ))}
              </div>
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
        </div>
      )}
      {(open || sending) && actions}
    </div>
  );
}

function Approvals({ view, refresh }: { view: LessonView; refresh: () => Promise<void> }) {
  const round = view.lesson.round;
  const current = view.proposals.filter((p) => p.round === round);
  const pending = current.filter((p) => p.status === "pending");
  const revising = current.some((p) => p.status === "revising");
  const groups = view.misconceptions.map((mis) => ({ mis, items: current.filter((p) => p.misconception_id === mis.id) })).filter((g) => g.items.length > 0);
  const rest = current.filter((p) => p.misconception_id === null);
  return (
    <section className="approvals">
      <div className="approvals-head">
        <div>
          <h2>
            {pending.length} draft{pending.length === 1 ? "" : "s"} for you to check
          </h2>
          <p className="muted">{round === 1 ? "Nothing reaches students until you approve it." : `Round ${round}: a different explanation for the students round ${round - 1} didn't reach.`}</p>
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
      {groups.map(({ mis, items }) => {
        const slide = items.find((p) => p.kind === "slide");
        return (
          <article key={mis.id} className={`fx status-${mis.status}`}>
            <MisHead mis={mis} view={view} />
            <div className="fx-slides">
              <BlamedSlide mis={mis} view={view} />
              {slide && (
                <>
                  <span className="fx-arrow" aria-hidden="true">→</span>
                  <ProposalItem key={`${slide.id}-${slide.revision}`} proposal={slide} view={view} refresh={refresh} readOnly={false} />
                </>
              )}
            </div>
            {items
              .filter((p) => p.kind !== "slide")
              .map((proposal) => (
                <ProposalItem key={`${proposal.id}-${proposal.revision}`} proposal={proposal} view={view} refresh={refresh} readOnly={false} />
              ))}
            <MisDetails mis={mis} view={view} />
          </article>
        );
      })}
      {rest.length > 0 && (
        <article className="fx">
          {rest.map((proposal) => (
            <ProposalItem key={`${proposal.id}-${proposal.revision}`} proposal={proposal} view={view} refresh={refresh} readOnly={false} />
          ))}
        </article>
      )}
    </section>
  );
}

// ---------- report ----------

function DeckDownloads({ view }: { view: LessonView }) {
  const added = view.slides.some((s) => s.origin === "agent");
  const name = `${view.lesson.title}${added ? " (updated)" : ""}`;
  return (
    <>
      <ActionButton kind={added ? "primary" : "ghost"} working="Preparing…" onAct={() => download(`/lessons/${view.lesson.id}/slides.pdf`, `${name}.pdf`)}>
        {added ? "Download the updated slides" : "Download the slides"}
      </ActionButton>
      <ActionButton kind="ghost" working="Preparing…" onAct={() => download(`/lessons/${view.lesson.id}/slides.pptx`, `${name}.pptx`)}>
        As PowerPoint
      </ActionButton>
    </>
  );
}

function ReportView({ view }: { view: LessonView }) {
  const report = view.lesson.report!;
  const added = view.slides.filter((s) => s.origin === "agent");
  return (
    <section className="panel report">
      <div className="rp-top">
        <h2>
          Loop closed in {report.rounds} round{report.rounds === 1 ? "" : "s"}
        </h2>
        <div className="row no-print">
          <DeckDownloads view={view} />
          <button className="btn ghost" onClick={() => window.print()}>
            Print the report
          </button>
        </div>
      </div>
      {report.items.length > 0 && <ImprovementChart items={report.items.map((i) => ({ label: i.label, before: i.baseline, after: i.final }))} />}
      <p className="rp-summary" dir="auto">
        {report.summary}
      </p>
      {added.length > 0 && (
        <>
          <h3>What changed in your deck</h3>
          <div className="rp-pairs">
            {added.map((slide) => {
              const mis = view.misconceptions.find((m) => m.id === slide.misconception_id);
              return (
                <div key={slide.id} className="rp-pair">
                  {mis && <BlamedSlide mis={mis} view={view} />}
                  <span className="fx-arrow" aria-hidden="true">→</span>
                  <figure className="fx-fig new">
                    <SlideImg path={slidePath(view, slide)} alt={`New slide ${slide.position}`} ratio={view.deck.ratio} />
                    <figcaption>
                      <strong>New slide {slide.position}</strong>
                      {mis && (
                        <span>
                          <span className="before-num">{pct(mis.baseline)}</span> → <span className="after-num">{pct(mis.mastery)}</span> understand it
                        </span>
                      )}
                    </figcaption>
                  </figure>
                </div>
              );
            })}
          </div>
        </>
      )}
      {report.struggling.length > 0 ? (
        <div className="struggling">
          <h3>
            {report.struggling.length} student{report.struggling.length === 1 ? "" : "s"} to follow up with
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
      {report.items.length > 0 && (
        <details className="fx-more">
          <summary>Round by round</summary>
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
        </details>
      )}
    </section>
  );
}

// ---------- tabs ----------

function SlidesTab({ view }: { view: LessonView }) {
  const added = view.slides.filter((s) => s.origin === "agent").length;
  const [which, setWhich] = useState<"after" | "before">("after");
  const flagged = new Map<number, string[]>();
  view.misconceptions.forEach((m) => m.analysis?.slide_positions.forEach((p) => flagged.set(p, [...(flagged.get(p) ?? []), m.label])));
  const shown = which === "after" ? view.slides : view.slides.filter((s) => s.origin !== "agent");
  let original = 0;
  return (
    <div>
      <div className="row between deck-bar">
        {added > 0 ? (
          <div className="seg" role="tablist" aria-label="Which deck">
            <button role="tab" aria-selected={which === "after"} className={which === "after" ? "on" : ""} onClick={() => setWhich("after")}>
              Updated deck ({view.slides.length})
            </button>
            <button role="tab" aria-selected={which === "before"} className={which === "before" ? "on" : ""} onClick={() => setWhich("before")}>
              Your original ({view.slides.length - added})
            </button>
          </div>
        ) : (
          <p className="muted">{view.slides.length} slides</p>
        )}
        <div className="row">
          <DeckDownloads view={view} />
        </div>
      </div>
      <div className="deck-grid">
        {shown.map((slide, index) => {
          const isOriginal = slide.origin !== "agent";
          if (isOriginal) original += 1;
          const causes = isOriginal ? flagged.get(original) : undefined;
          const mis = view.misconceptions.find((m) => m.id === slide.misconception_id);
          return (
            <figure key={slide.id} className={`deck-slide ${isOriginal ? "" : "agent"} ${causes ? "flagged" : ""}`}>
              <SlideImg
                path={`${slidePath(view, slide, true)}${which === "before" ? "&orig=1" : ""}`}
                alt={`Slide ${index + 1}: ${slide.title}`}
                ratio={view.deck.ratio}
                badge={!isOriginal ? <span className="deck-badge new">New</span> : undefined}
              />
              <figcaption dir="auto">
                <span className="deck-n">{index + 1}</span>
                {!isOriginal && mis ? `Fixes: ${mis.label}` : causes ? <span className="deck-cause">Linked to: {causes.join("; ")}</span> : slide.title}
              </figcaption>
            </figure>
          );
        })}
      </div>
    </div>
  );
}

// ---------- step: add the quiz and the assignment ----------

const PARTS = [
  { key: "quiz", name: "Quiz", hint: "Multiple choice, short answers, or code." },
  { key: "assignment", name: "Assignment", hint: "A practice sheet: write a method, trace, explain." },
] as const;
const TYPE_NAME: Record<string, string> = { mcq: "multiple choice", short: "written", code: "code" };

function PartCard({ part, view, questions, onDone }: { part: (typeof PARTS)[number]; view: LessonView; questions: Question[]; onDone: (next: Quiz) => Promise<void> }) {
  const lessonId = view.lesson.id;
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const kinds = [...new Set(questions.map((q) => q.type))].map((t) => TYPE_NAME[t]).join(", ");
  const read = async () => {
    const form = new FormData();
    if (file) form.set("file", file);
    form.set("text", text);
    form.set("part", part.key);
    await onDone(await api(`/lessons/${lessonId}/quiz/import`, { form }));
    setAdding(false);
    setFile(null);
    setText("");
  };
  return (
    <div className={`part ${questions.length ? "has" : ""}`}>
      <div className="part-head">
        <h3>{part.name}</h3>
        {questions.length > 0 ? (
          <span className="pill resolved">
            {questions.length} question{questions.length === 1 ? "" : "s"} · {kinds}
          </span>
        ) : (
          <span className="muted">{part.hint}</span>
        )}
      </div>
      {adding ? (
        <>
          <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} dir="auto" placeholder="Paste it in any layout, or choose the file" />
          <div className="row">
            <label className="file-pick">
              <input type="file" accept=".pdf,.pptx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              {file ? file.name : "Choose a file"}
            </label>
            <ActionButton working="Reading it (up to a minute)…" disabled={!file && !text.trim()} onAct={read}>
              {part.key === "quiz" ? "Read my quiz" : "Read my assignment"}
            </ActionButton>
            <button className="btn quiet" onClick={() => setAdding(false)}>
              Cancel
            </button>
          </div>
        </>
      ) : (
        <div className="row">
          <button className="btn ghost" onClick={() => setAdding(true)}>
            {questions.length ? "Replace with another file" : part.key === "quiz" ? "I have a quiz" : "I have an assignment"}
          </button>
          {part.key === "quiz" && questions.length === 0 && (
            <ActionButton kind="ghost" working="Writing the quiz (up to a minute)…" onAct={async () => onDone(await api(`/lessons/${lessonId}/quiz/generate`, { json: { count: 8 } }))}>
              Write one from my slides
            </ActionButton>
          )}
        </div>
      )}
    </div>
  );
}

function QuizSetup({ view, refresh }: { view: LessonView; refresh: () => Promise<void> }) {
  const quiz = view.quizzes.find((q) => q.kind === "main");
  const [draft, setDraft] = useState<Question[] | null>(null);
  const [title, setTitle] = useState("");
  const loaded = useRef("");
  useEffect(() => {
    const mark = quiz ? `${quiz.id}:${JSON.stringify(quiz.questions).length}` : "";
    if (quiz && loaded.current !== mark) {
      loaded.current = mark;
      setDraft(quiz.questions);
      setTitle(quiz.title);
    }
  }, [quiz]);
  const take = async (next: Quiz) => {
    loaded.current = `${next.id}:${JSON.stringify(next.questions).length}`;
    setDraft(next.questions);
    setTitle(next.title);
    await refresh();
  };
  const dirty = quiz && draft && (JSON.stringify(draft) !== JSON.stringify(quiz.questions) || title !== quiz.title);
  const save = async () => take(await api(`/quizzes/${quiz!.id}`, { method: "PUT", json: { title, questions: draft } }));
  const of = (key: string) => (draft ?? []).filter((q) => (q.source ?? "quiz") === key);

  return (
    <section className="panel">
      <h2>What will students answer?</h2>
      <p className="muted">{view.slides.length} slides are in. Add a quiz, an assignment, or both. The agents read every answer, code included.</p>
      <div className="parts">
        {PARTS.map((part) => (
          <PartCard key={part.key} part={part} view={view} questions={of(part.key)} onDone={take} />
        ))}
      </div>
      {quiz && draft && (
        <>
          <h3 className="review-title">Review the questions</h3>
          <p className="muted">Check the answer keys and model answers. They can't be edited once students can see them.</p>
          {PARTS.filter((part) => of(part.key).length > 0).map((part) => (
            <details key={part.key} className="part-review" open={of(part.key).length <= 3}>
              <summary>
                {part.name} ({of(part.key).length})
              </summary>
              <QuestionEditor
                questions={of(part.key)}
                source={part.key}
                onChange={(next) => setDraft([...(part.key === "quiz" ? next : of("quiz")), ...(part.key === "assignment" ? next : of("assignment"))])}
              />
            </details>
          ))}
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
              Open for the class
            </ActionButton>
          </div>
        </>
      )}
    </section>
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
                  {stat?.wrong_answers && stat.wrong_answers.length > 0 && (
                    <ul className="mistakes">
                      {stat.wrong_answers.map((w) => (
                        <li key={w.text}>
                          <strong>{w.count}</strong> {w.text}
                        </li>
                      ))}
                    </ul>
                  )}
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
  const [logOpen, setLogOpen] = useState(false);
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
            <button className="btn ghost small log-button" onClick={() => setLogOpen(true)}>
              {lesson.busy && <span className="dot pulse" />}
              Agent activity
            </button>
          </nav>
        </div>
      </div>
      <main className="wrap lesson-one">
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
              {lesson.busy && <AgentStrip view={view} />}
              {lesson.stage === "done" && lesson.report && <ReportView view={view} />}
              {lesson.stage === "approval" && !lesson.busy && <Approvals view={view} refresh={refresh} />}
              {lesson.stage === "approval" && lesson.busy && view.proposals.some((p) => p.status === "revising") && <Approvals view={view} refresh={refresh} />}
              <Diagnosis
                view={view}
                exclude={lesson.stage === "approval" ? view.proposals.filter((p) => p.round === lesson.round && p.misconception_id !== null).map((p) => p.misconception_id as number) : []}
                title={lesson.stage === "approval" ? "Already fixed" : lesson.stage === "done" ? "Each misconception" : undefined}
                compact={lesson.stage === "done"}
              />
              {past.length > 0 && (
                <details className="past">
                  <summary>What you approved earlier ({past.length})</summary>
                  {past
                    .filter((p) => p.kind !== "slide")
                    .map((proposal) => (
                      <ProposalItem key={proposal.id} proposal={proposal} view={view} refresh={refresh} readOnly />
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
      </main>
      {logOpen && (
        <div className="drawer-back" onClick={() => setLogOpen(false)}>
          <div className="drawer" onClick={(e) => e.stopPropagation()}>
            <button className="btn quiet small drawer-close" onClick={() => setLogOpen(false)}>
              Close
            </button>
            <Timeline events={view.events} busy={lesson.busy} model={view.model} />
          </div>
        </div>
      )}
    </div>
  );
}
