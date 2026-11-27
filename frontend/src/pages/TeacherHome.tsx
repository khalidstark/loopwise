import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api, setTeacherKey } from "../api";
import { ActionButton, Logo, SlideImg, usePolling } from "../ui";

const STAGE: Record<string, string> = {
  setup: "Needs a quiz",
  quiz_open: "Quiz open",
  analysing: "Agents working",
  approval: "Needs your approval",
  followup_open: "Follow-up quiz open",
  checking: "Checking the fix",
  done: "Loop closed",
};

export function TeacherBar({ crumb }: { crumb?: { label: string; to?: string } }) {
  return (
    <header className="topbar">
      <div className="crumbs">
        <Link to="/" className="plain">
          <Logo />
        </Link>
        <Link to="/teach">My classes</Link>
        <Link to="/curriculum">Curriculum</Link>
        {crumb && <span aria-current="page">{crumb.label}</span>}
      </div>
      <Link to="/how" className="btn quiet small">
        How it works
      </Link>
    </header>
  );
}

export function KeyGate({ onDone }: { onDone: () => void }) {
  const [key, setKey] = useState("");
  return (
    <form
      className="panel narrow"
      onSubmit={(e) => {
        e.preventDefault();
        setTeacherKey(key.trim());
        onDone();
      }}
    >
      <h2>Teacher key</h2>
      <p>This server is locked. Enter the teacher key it was started with.</p>
      <label className="field">
        <span>Key</span>
        <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoFocus />
      </label>
      <button className="btn primary">Unlock</button>
    </form>
  );
}

export default function TeacherHome() {
  const navigate = useNavigate();
  const [locked, setLocked] = useState(false);
  const { data, error, refresh } = usePolling(
    async () => {
      try {
        return await api("/teacher");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) setLocked(true);
        throw e;
      }
    },
    4000,
    [locked],
  );
  const startDemo = async () => {
    const { lesson_id } = await api("/demo", { method: "POST" });
    navigate(`/teach/lesson/${lesson_id}`);
  };

  return (
    <div className="page">
      <TeacherBar />
      <main className="wrap">
        {locked && !data ? (
          <KeyGate
            onDone={() => {
              setLocked(false);
              refresh();
            }}
          />
        ) : (
          <>
            <div className="page-head">
              <h1>My classes</h1>
              <div className="row">
                <ActionButton kind="ghost" onAct={startDemo} working="Setting up…">
                  Load the demo lesson
                </ActionButton>
                <Link to="/teach/new" className="btn primary">
                  New lesson
                </Link>
              </div>
            </div>
            {error && !data && <p className="notice bad">{error}</p>}
            {data && data.courses.length === 0 && (
              <div className="empty">
                <h2>No lessons yet</h2>
                <p>
                  Upload your slides, or load the demo: a real lecture, a quiz and 30 simulated students.
                </p>
                <div className="row">
                  <ActionButton onAct={startDemo} working="Setting up…">
                    Load the demo lesson
                  </ActionButton>
                  <Link to="/teach/new" className="btn ghost">
                    Upload my own lesson
                  </Link>
                </div>
              </div>
            )}
            {data?.courses.map((course: any) => (
              <section key={course.id} className="course">
                <div className="course-head">
                  <h2>{course.name}</h2>
                  <span className="meta">
                    Class code <code className="code">{course.code}</code>
                  </span>
                  <span className="meta">{course.students} students</span>
                  <span className="grow" />
                  <Link to={`/teach/new?course=${course.id}`} className="btn quiet small">
                    Add a lesson
                  </Link>
                  <ActionButton
                    kind="quiet"
                    onAct={async () => {
                      if (!window.confirm(`Delete “${course.name}” with all its lessons, students and results? This can't be undone.`)) return;
                      await api(`/courses/${course.id}`, { method: "DELETE" });
                      await refresh();
                    }}
                  >
                    Delete class
                  </ActionButton>
                </div>
                {course.lessons.length === 0 && <p className="muted">No lessons in this class yet.</p>}
                <ul className="lesson-list">
                  {course.lessons.map((lesson: any) => (
                    <li key={lesson.id}>
                      <Link to={`/teach/lesson/${lesson.id}`} className="lesson-row">
                        {lesson.cover && (
                          <span className="cover">
                            <SlideImg path={`/lessons/${lesson.id}/slides/${lesson.cover}.png?w=640`} alt="" zoom={false} ratio={4 / 3} />
                          </span>
                        )}
                        <strong>{lesson.title}</strong>
                        <span className={`stage stage-${lesson.stage}`}>{lesson.error ? "Stopped with an error" : lesson.busy ? "Agents working" : (STAGE[lesson.stage] ?? lesson.stage)}</span>
                        {lesson.pending > 0 && <span className="pill marker">{lesson.pending} to approve</span>}
                        {lesson.misconceptions > 0 && <span className="meta">{lesson.misconceptions} misconceptions found</span>}
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </>
        )}
      </main>
    </div>
  );
}
