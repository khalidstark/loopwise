import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { LETTERS, api } from "../api";
import { ActionButton, Markdown, usePolling, SlideImg } from "../ui";
import { StudentBar } from "./Student";

function TakeQuiz({ quiz, token, refresh }: { quiz: any; token: string; refresh: () => Promise<void> }) {
  const [answers, setAnswers] = useState<Record<string, number | string>>({});
  const mixed = new Set(quiz.questions.map((q: any) => q.source ?? "quiz")).size > 1;
  const answered = quiz.questions.filter((q: any) => answers[q.id] !== undefined && answers[q.id] !== "").length;
  return (
    <section className="panel take">
      <h2 dir="auto">{quiz.title}</h2>
      <p className="muted">
        {quiz.kind === "followup" ? "A short check after your feedback. Read the feedback below first if you have any." : "Answer every question. You see your results as soon as you hand it in."}
      </p>
      {quiz.questions.map((question: any, index: number) => (
        <div key={question.id}>
          {mixed && (index === 0 || (quiz.questions[index - 1].source ?? "quiz") !== (question.source ?? "quiz")) && (
            <h3 className="take-part">{(question.source ?? "quiz") === "assignment" ? "Assignment" : "Quiz"}</h3>
          )}
          <fieldset className="take-q">
            <legend>
              <span className="qnum">Q{index + 1}</span>
              {question.type === "code" && <span className="q-type">Write code</span>}
            </legend>
            <Markdown text={question.prompt} />
            {question.type === "mcq" ? (
              <div className="choices">
                {question.options.map((option: string, o: number) => (
                  <label key={o} className={`choice ${answers[question.id] === o ? "picked" : ""}`}>
                    <input type="radio" name={`${quiz.id}-${question.id}`} checked={answers[question.id] === o} onChange={() => setAnswers({ ...answers, [question.id]: o })} />
                    <span className="letter">{LETTERS[o]}</span>
                    <span dir="auto">{option}</span>
                  </label>
                ))}
              </div>
            ) : question.type === "code" ? (
              <textarea
                className="code-area"
                rows={10}
                dir="ltr"
                spellCheck={false}
                value={(answers[question.id] as string) ?? ""}
                onChange={(e) => setAnswers({ ...answers, [question.id]: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key !== "Tab" || e.shiftKey) return;
                  e.preventDefault();
                  const el = e.currentTarget;
                  const at = el.selectionStart;
                  const next = el.value.slice(0, at) + "    " + el.value.slice(el.selectionEnd);
                  setAnswers({ ...answers, [question.id]: next });
                  requestAnimationFrame(() => el.setSelectionRange(at + 4, at + 4));
                }}
                placeholder="Write your code here"
              />
            ) : (
              <textarea rows={2} dir="auto" value={(answers[question.id] as string) ?? ""} onChange={(e) => setAnswers({ ...answers, [question.id]: e.target.value })} placeholder="Your answer" />
            )}
          </fieldset>
        </div>
      ))}
      <div className="row sticky-actions">
        <span className="muted">
          {answered} of {quiz.questions.length} answered
        </span>
        <ActionButton
          disabled={answered < quiz.questions.length}
          working="Handing in…"
          onAct={async () => {
            await api(`/quizzes/${quiz.id}/submit`, { json: { answers }, token });
            await refresh();
          }}
        >
          Hand in the quiz
        </ActionButton>
      </div>
    </section>
  );
}

function QuizResult({ quiz }: { quiz: any }) {
  const waiting = quiz.questions.some((q: any) => q.correct === null || q.correct === undefined);
  return (
    <details className="result">
      <summary>
        <span dir="auto">{quiz.title}</span>
        <strong>
          {quiz.score[0]} of {quiz.score[1]} correct{waiting ? " so far" : ""}
        </strong>
      </summary>
      {quiz.questions.map((question: any, index: number) => (
        <div key={question.id} className={`result-q ${question.correct ? "ok" : question.correct === false ? "no" : ""}`}>
          <div className="question-head">
            <span className="qnum">Q{index + 1}</span>
            <Markdown text={question.prompt} />
          </div>
          {question.type === "mcq" ? (
            <ol className="options">
              {question.options.map((option: string, o: number) => (
                <li key={o} className={o === question.correct_index ? "right" : o === question.your_answer ? "trap" : ""}>
                  <span className="letter">{LETTERS[o]}</span>
                  <span className="option-text" dir="auto">
                    {option}
                  </span>
                  {o === question.your_answer && <span className={`tag ${question.correct ? "ok" : "warn"}`}>Your answer</span>}
                  {o === question.correct_index && !question.correct && <span className="tag ok">Correct</span>}
                </li>
              ))}
            </ol>
          ) : (
            <div className="written-result">
              <p className="muted">You wrote:</p>
              <pre dir={question.type === "code" ? "ltr" : "auto"}>{question.your_answer || "(blank)"}</pre>
              {question.correct === null || question.correct === undefined ? (
                <p className="muted">Waiting to be marked.</p>
              ) : question.correct ? (
                <p className="after-num">Correct.</p>
              ) : (
                <details>
                  <summary>Model answer</summary>
                  <pre dir={question.type === "code" ? "ltr" : "auto"}>{question.model_answer}</pre>
                </details>
              )}
            </div>
          )}
        </div>
      ))}
    </details>
  );
}

function HelpCard({ help, token, refresh }: { help: any; token: string; refresh: () => Promise<void> }) {
  const [message, setMessage] = useState("");
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");
  const done = help.practice.filter((p: any) => p.choice !== undefined).length;
  const right = help.practice.filter((p: any) => p.correct).length;
  const current = help.practice.findIndex((p: any) => p.choice === undefined);
  const missed = help.practice.some((p: any) => p.correct === false);
  const ask = async (text: string) => {
    if (!text.trim() || asking) return;
    setAsking(true);
    setAskError("");
    try {
      await api(`/help/${help.id}/ask`, { json: { message: text }, token });
      setMessage("");
      await refresh();
    } catch (e) {
      setAskError(e instanceof Error ? e.message : "The tutor couldn't answer. Try again.");
    } finally {
      setAsking(false);
    }
  };
  return (
    <article className={`help ${help.status === "resolved" ? "fixed" : ""}`}>
      <header>
        <h3 dir="auto">{help.headline}</h3>
        {help.status === "resolved" ? <span className="pill resolved">You fixed this</span> : <span className="pill active">Working on it</span>}
      </header>
      {help.your_answers.length > 0 && (
        <div className="yours">
          <p className="yours-title">What you answered</p>
          {help.your_answers.map((a: any, i: number) => (
            <div key={i} className="yours-item">
              <Markdown text={a.question} className="yours-q" />
              {String(a.yours).includes("\n") || String(a.correct).includes("\n") ? (
                <div className="yours-code">
                  <div>
                    <p>
                      <span className="wrong-mark">✗</span> What you wrote
                    </p>
                    <pre dir="ltr">{a.yours}</pre>
                  </div>
                  <details>
                    <summary>
                      <span className="right-mark">✓</span> A correct solution
                    </summary>
                    <pre dir="ltr">{a.correct}</pre>
                  </details>
                </div>
              ) : (
                <>
                  <p>
                    <span className="wrong-mark">✗</span> <span dir="auto">{a.yours}</span>
                  </p>
                  <p>
                    <span className="right-mark">✓</span> <span dir="auto">{a.correct}</span>
                  </p>
                </>
              )}
            </div>
          ))}
        </div>
      )}
      <Markdown text={help.explanation} className="explain" />

      <div className="practice">
        <h4>
          Practice{" "}
          <span className="muted">
            {done === help.practice.length ? `${right} of ${help.practice.length} right` : `question ${Math.min(done + 1, help.practice.length)} of ${help.practice.length}`}
          </span>
        </h4>
        {help.practice.map((question: any, index: number) => {
          const answeredNow = question.choice !== undefined;
          if (!answeredNow && index !== current) return null;
          return (
            <div key={index} className="practice-q">
              <Markdown text={question.prompt} />
              <div className="choices">
                {question.options.map((option: string, o: number) => {
                  const state = answeredNow ? (o === question.correct_index ? "right" : o === question.choice ? "wrong" : "") : "";
                  return (
                    <PracticeChoice
                      key={o}
                      label={LETTERS[o]}
                      text={option}
                      state={state}
                      disabled={answeredNow}
                      onPick={async () => {
                        await api(`/help/${help.id}/practice`, { json: { index, choice: o }, token });
                        await refresh();
                      }}
                    />
                  );
                })}
              </div>
              {answeredNow && (
                <p className={`verdict ${question.correct ? "ok" : "no"}`} dir="auto">
                  <strong>{question.correct ? "Right." : "Not quite."}</strong> {question.explanation}
                </p>
              )}
            </div>
          );
        })}
      </div>

      <div className="tutor">
        <h4>Ask the tutor</h4>
        {help.chat.length === 0 && <p className="muted">Still unsure? Ask about this mistake in your own words.</p>}
        <div className="chat" aria-live="polite">
          {help.chat.map((m: any, i: number) => (
            <div key={i} className={`bubble ${m.role}`}>
              {m.role === "tutor" ? <Markdown text={m.text} /> : <p dir="auto">{m.text}</p>}
            </div>
          ))}
          {asking && <div className="bubble tutor thinking">Thinking…</div>}
        </div>
        <div className="quick">
          <button className="btn quiet small" disabled={asking} onClick={() => ask(missed ? "I got a practice question wrong. Can you explain it a different way?" : "Can you explain it a different way?")}>
            Explain it a different way
          </button>
          <button className="btn quiet small" disabled={asking} onClick={() => ask("Can you give me one more example to try?")}>
            Give me another example
          </button>
        </div>
        <form
          className="ask"
          onSubmit={(e) => {
            e.preventDefault();
            ask(message);
          }}
        >
          <input type="text" value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Type your question" dir="auto" maxLength={600} aria-label="Your question for the tutor" />
          <button className="btn primary" disabled={asking || !message.trim()}>
            Ask
          </button>
        </form>
        {askError && (
          <p className="action-error" role="alert">
            {askError}
          </p>
        )}
      </div>
    </article>
  );
}

function PracticeChoice({ label, text, state, disabled, onPick }: { label: string; text: string; state: string; disabled: boolean; onPick: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      className={`choice as-button ${state}`}
      disabled={disabled || busy}
      onClick={async () => {
        setBusy(true);
        try {
          await onPick();
        } finally {
          setBusy(false);
        }
      }}
    >
      <span className="letter">{label}</span>
      <span dir="auto">{text}</span>
      {state === "right" && <span className="tag ok">Correct</span>}
      {state === "wrong" && <span className="tag warn">Your answer</span>}
    </button>
  );
}

export default function StudentLesson() {
  const { token = "", id } = useParams();
  const { data, error, refresh } = usePolling(() => api(`/me/lessons/${id}`, { token }), 4000, [token, id]);
  if (!data)
    return (
      <div className="page">
        <StudentBar home={`/learn/${token}`} />
        <main className="wrap narrow">{error ? <p className="notice bad">{error}</p> : <p className="muted">Loading…</p>}</main>
      </div>
    );
  const toTake = data.quizzes.filter((q: any) => q.status === "open" && !q.submitted);
  const results = data.quizzes.filter((q: any) => q.submitted);
  const currentRound = Math.max(0, ...data.help.map((h: any) => h.round));
  const currentHelp = data.help.filter((h: any) => h.round === currentRound);
  const olderHelp = data.help.filter((h: any) => h.round !== currentRound);
  const newSlides = data.slides.filter((s: any) => s.origin === "agent");
  const mainDone = results.some((q: any) => q.kind === "main");
  const followup = toTake.find((q: any) => q.kind === "followup");
  const main = toTake.find((q: any) => q.kind === "main");

  return (
    <div className="page">
      <StudentBar name={data.student.name} home={`/learn/${token}`} />
      <main className="wrap narrow student-lesson">
        <h1 dir="auto">{data.lesson.title}</h1>

        {main && <TakeQuiz quiz={main} token={token} refresh={refresh} />}

        {!main && mainDone && data.help.length === 0 && toTake.length === 0 && (
          <div className="panel">
            <h2>{data.lesson.stage === "done" || data.lesson.stage === "followup_open" ? "No feedback needed" : "Quiz handed in"}</h2>
            <p className="muted">
              {data.lesson.stage === "done" || data.lesson.stage === "followup_open"
                ? "Your answers didn't show any of the mistakes the class is working on."
                : "Your results are below. If your answers show a mistake worth working on, personal feedback will appear here once your teacher has approved it."}
            </p>
          </div>
        )}

        {currentHelp.length > 0 && (
          <section>
            <h2 className="section-title">Feedback on your own answers</h2>
            <p className="muted">Written for the mistake you made, and checked by your teacher. Read it, try the practice, then take the follow-up quiz.</p>
            {currentHelp.map((help: any) => (
              <HelpCard key={help.id} help={help} token={token} refresh={refresh} />
            ))}
          </section>
        )}

        {followup && <TakeQuiz quiz={followup} token={token} refresh={refresh} />}

        {newSlides.length > 0 && (
          <details className="result">
            <summary>
              <span>New slides your teacher added to this lesson</span>
              <strong>{newSlides.length}</strong>
            </summary>
            {newSlides.map((slide: any) => (
              <div key={slide.id} className="new-slide">
                <SlideImg path={`/me/lessons/${data.lesson.id}/slides/${slide.id}.png`} token={token} alt={slide.title} ratio={data.deck?.ratio} />
              </div>
            ))}
          </details>
        )}

        {olderHelp.length > 0 && (
          <details className="result">
            <summary>
              <span>Earlier feedback</span>
              <strong>{olderHelp.length}</strong>
            </summary>
            {olderHelp.map((help: any) => (
              <HelpCard key={help.id} help={help} token={token} refresh={refresh} />
            ))}
          </details>
        )}

        {results.length > 0 && (
          <section>
            <h2 className="section-title">Your quiz results</h2>
            {results.map((quiz: any) => (
              <QuizResult key={quiz.id} quiz={quiz} />
            ))}
          </section>
        )}
        <p className="muted">
          <Link to={`/learn/${token}`}>Back to my lessons</Link>
        </p>
      </main>
    </div>
  );
}
