import DOMPurify from "dompurify";
import { marked } from "marked";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LETTERS, image, type Question } from "./api";

marked.setOptions({ breaks: true, gfm: true });

/** Model- and teacher-written text, rendered as sanitised markdown. */
export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  const html = useMemo(() => DOMPurify.sanitize(marked.parse(text ?? "", { async: false }) as string), [text]);
  return <div className={`md ${className}`} dir="auto" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function Logo() {
  return (
    <span className="logo">
      <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true">
        <rect width="32" height="32" rx="8" fill="var(--ink)" />
        <path d="M22 12a7 7 0 1 0 1 6" fill="none" stroke="var(--marker)" strokeWidth="3" strokeLinecap="round" />
        <path d="M19 11h4V7" fill="none" stroke="var(--marker)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      Loopwise
    </span>
  );
}

/** A button that shows it is working and reports failures next to itself. */
export function ActionButton({
  onAct,
  children,
  kind = "primary",
  disabled,
  working,
  title,
}: {
  onAct: () => Promise<unknown>;
  children: ReactNode;
  kind?: "primary" | "ghost" | "quiet" | "danger";
  disabled?: boolean;
  working?: string;
  title?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => () => void (alive.current = false), []);
  return (
    <span className="action">
      <button
        className={`btn ${kind}`}
        disabled={disabled || busy}
        title={title}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            await onAct();
          } catch (e) {
            if (alive.current) setError(e instanceof Error ? e.message : "That didn't work.");
          } finally {
            if (alive.current) setBusy(false);
          }
        }}
      >
        {busy ? (working ?? "Working…") : children}
      </button>
      {error && (
        <span className="action-error" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}

/** Poll a loader. Returns the latest data, an error message, and a manual refresh. */
export function usePolling<T>(load: () => Promise<T>, intervalMs: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const loader = useRef(load);
  loader.current = load;
  const refresh = useRef(async () => {});
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const next = await loader.current();
        if (!stopped) {
          setData(next);
          setError("");
        }
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : "Couldn't load.");
      }
    };
    const loop = async () => {
      if (!document.hidden) await tick();
      if (!stopped) timer = setTimeout(loop, intervalMs);
    };
    refresh.current = tick;
    loop();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intervalMs, ...deps]);
  return { data, error, refresh: () => refresh.current() };
}

/** Read-only multiple-choice question, with the right answer and (optionally) counts and the trap marked. */
export function QuestionCard({
  question,
  number,
  counts,
  total,
  trapLabel,
  mistake,
}: {
  question: Question;
  number: number;
  counts?: number[];
  total?: number;
  trapLabel?: string;
  mistake?: { label: string; example?: string; count?: number };
}) {
  return (
    <div className="question">
      <div className="question-head">
        <span className="qnum">Q{number}</span>
        <Markdown text={question.prompt} />
      </div>
      {question.type === "mcq" ? (
        <ol className="options">
          {question.options.map((option, index) => {
            const right = index === question.correct_index;
            const trap = index === question.trap_index;
            const share = counts && total ? counts[index] / total : 0;
            return (
              <li key={index} className={right ? "right" : trap ? "trap" : ""}>
                {counts && <span className="option-bar" style={{ width: `${share * 100}%` }} />}
                <span className="letter">{LETTERS[index]}</span>
                <span className="option-text" dir="auto">
                  {option}
                </span>
                {right && <span className="tag ok">Correct</span>}
                {trap && <span className="tag warn">{trapLabel ?? "Misconception answer"}</span>}
                {counts && <span className="count">{counts[index]}</span>}
              </li>
            );
          })}
        </ol>
      ) : (
        <>
          {mistake && (
            <div className="mistake">
              <p>
                <span className="tag warn">{trapLabel ?? "Mistake"}</span> <strong>{mistake.label}</strong>
                {mistake.count ? <span className="count"> {mistake.count} students</span> : null}
              </p>
              {mistake.example && <pre dir="ltr">{mistake.example}</pre>}
            </div>
          )}
          <details className="model-answer">
            <summary>Model answer</summary>
            {question.type === "code" ? <pre dir="ltr">{question.answer || "—"}</pre> : <span dir="auto">{question.answer || "—"}</span>}
          </details>
        </>
      )}
    </div>
  );
}

/** Editable list of questions (quiz drafts and follow-up quizzes). */
export function QuestionEditor({
  questions,
  onChange,
  fixedCount = false,
  source,
}: {
  questions: Question[];
  onChange: (next: Question[]) => void;
  fixedCount?: boolean;
  source?: "quiz" | "assignment";
}) {
  const add = (type: Question["type"]) =>
    onChange([...questions, { id: `n${Date.now()}`, type, source, prompt: "", options: type === "mcq" ? ["", "", "", ""] : [], correct_index: 0, answer: "" }]);
  const patch = (index: number, change: Partial<Question>) => onChange(questions.map((q, i) => (i === index ? { ...q, ...change } : q)));
  return (
    <div className="q-editor">
      {questions.map((question, index) => (
        <fieldset key={question.id} className="q-edit">
          <legend>
            Question {index + 1}
            {question.type !== "mcq" && <span className="q-type">{question.type === "code" ? "Code" : "Written"}</span>}
          </legend>
          <label className="field">
            <span>Question</span>
            <textarea value={question.prompt} rows={Math.min(12, Math.max(2, question.prompt.split("\n").length))} onChange={(e) => patch(index, { prompt: e.target.value })} dir="auto" />
          </label>
          {question.type === "mcq" ? (
            <div className="opt-edit">
              {question.options.map((option, o) => (
                <label key={o} className={`opt-row ${o === question.correct_index ? "is-right" : ""}`}>
                  <input type="radio" name={`correct-${question.id}`} checked={o === question.correct_index} onChange={() => patch(index, { correct_index: o })} aria-label={`Option ${LETTERS[o]} is correct`} />
                  <span className="letter">{LETTERS[o]}</span>
                  <input type="text" value={option} dir="auto" onChange={(e) => patch(index, { options: question.options.map((x, i) => (i === o ? e.target.value : x)) })} aria-label={`Option ${LETTERS[o]}`} />
                </label>
              ))}
              <p className="hint">Select the circle next to the correct option.</p>
            </div>
          ) : (
            <label className="field">
              <span>{question.type === "code" ? "Model solution (answers are checked against what it does, not its wording)" : "Model answer"}</span>
              {question.type === "code" ? (
                <textarea className="code-area" spellCheck={false} dir="ltr" rows={Math.min(16, Math.max(4, (question.answer ?? "").split("\n").length))} value={question.answer ?? ""} onChange={(e) => patch(index, { answer: e.target.value })} />
              ) : (
                <input type="text" value={question.answer ?? ""} dir="auto" onChange={(e) => patch(index, { answer: e.target.value })} />
              )}
            </label>
          )}
          {!fixedCount && (
            <button className="btn quiet small" onClick={() => onChange(questions.filter((_, i) => i !== index))}>
              Remove question
            </button>
          )}
        </fieldset>
      ))}
      {!fixedCount && (
        <div className="row">
          <button className="btn ghost" onClick={() => add("mcq")}>
            Add multiple choice
          </button>
          <button className="btn ghost" onClick={() => add("short")}>
            Add a written question
          </button>
          <button className="btn ghost" onClick={() => add("code")}>
            Add a code question
          </button>
        </div>
      )}
    </div>
  );
}

/** Before and after on one track: a red dot where the class started, a green one where it is now. */
export function BeforeAfter({ before, after, steps }: { before: number; after: number; steps?: number[] }) {
  const lo = Math.min(before, after) * 100;
  const hi = Math.max(before, after) * 100;
  return (
    <div className="ba" role="img" aria-label={`Understanding went from ${Math.round(before * 100)}% to ${Math.round(after * 100)}%`}>
      <div className="ba-track">
        <span className="ba-span" style={{ left: `${lo}%`, width: `${hi - lo}%` }} />
        {(steps ?? []).map((step, i) => (
          <span key={i} className="ba-dot mid" style={{ left: `${step * 100}%` }} />
        ))}
        <span className="ba-dot before" style={{ left: `${before * 100}%` }} />
        <span className="ba-dot after" style={{ left: `${after * 100}%` }} />
      </div>
      <div className="ba-scale">
        <span>0%</span>
        <span>50%</span>
        <span>100%</span>
      </div>
    </div>
  );
}

/** Before and after as paired bars, one pair per misconception. */
export function ImprovementChart({ items }: { items: { label: string; before: number; after: number }[] }) {
  return (
    <figure className="chart">
      <figcaption>
        Share of the class who understand each idea
        <span className="legend">
          <span className="key before" /> Before the fix
          <span className="key after" /> After
        </span>
      </figcaption>
      <div className="chart-plot" role="img" aria-label={items.map((i) => `${i.label}: ${Math.round(i.before * 100)}% before, ${Math.round(i.after * 100)}% after`).join(". ")}>
        <div className="chart-grid" aria-hidden="true">
          <span>100%</span>
          <span>50%</span>
          <span>0%</span>
        </div>
        {items.map((item) => (
          <div key={item.label} className="chart-group">
            <div className="chart-bars">
              <div className="bar before" style={{ height: `${item.before * 100}%` }}>
                <span>{Math.round(item.before * 100)}%</span>
              </div>
              <div className="bar after" style={{ height: `${item.after * 100}%` }}>
                <span>{Math.round(item.after * 100)}%</span>
              </div>
            </div>
            <p dir="auto">
              {item.label}
              <strong>+{Math.round((item.after - item.before) * 100)} points</strong>
            </p>
          </div>
        ))}
      </div>
    </figure>
  );
}

/** A slide as a picture. Click to see it full size. */
export function SlideImg({ path, token, alt, ratio = 4 / 3, zoom = true, badge }: { path: string; token?: string; alt: string; ratio?: number; zoom?: boolean; badge?: ReactNode }) {
  const [url, setUrl] = useState("");
  const [big, setBig] = useState("");
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    setUrl("");
    setFailed(false);
    image(path, token).then((next) => live && setUrl(next), () => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [path, token]);
  useEffect(() => {
    if (!open) return;
    image(path.replace("?w=640", ""), token).then(setBig, () => {});
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);
  const picture = url ? <img src={url} alt={alt} /> : <span className="slide-wait">{failed ? "Couldn't load" : ""}</span>;
  return (
    <>
      {zoom ? (
        <button type="button" className="slide-img" style={{ aspectRatio: String(ratio) }} onClick={() => url && setOpen(true)} aria-label={`${alt}. Open full size`}>
          {picture}
          {badge}
        </button>
      ) : (
        <span className="slide-img" style={{ aspectRatio: String(ratio) }}>
          {picture}
          {badge}
        </span>
      )}
      {open && (
        <div className="lightbox" role="dialog" aria-modal="true" aria-label={alt} onClick={() => setOpen(false)}>
          <img src={big || url} alt={alt} />
          <button type="button" className="btn ghost" autoFocus>
            Close
          </button>
        </div>
      )}
    </>
  );
}
