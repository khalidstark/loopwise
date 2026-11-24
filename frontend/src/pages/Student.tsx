import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { Logo, usePolling } from "../ui";

export function StudentBar({ name, home }: { name?: string; home?: string }) {
  return (
    <header className="topbar student">
      <div className="crumbs">
        <Link to="/" className="plain">
          <Logo />
        </Link>
        {home && <Link to={home}>My lessons</Link>}
      </div>
      {name && <span className="who">{name}</span>}
    </header>
  );
}

export function StudentJoin() {
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (!code.trim() || !name.trim()) return setError("Enter the class code and your name.");
    setBusy(true);
    try {
      const { token } = await api("/join", { json: { code, name } });
      navigate(`/learn/${token}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't join.");
      setBusy(false);
    }
  };
  return (
    <div className="page">
      <StudentBar />
      <main className="wrap narrow">
        <h1>Join your class</h1>
        <p className="muted">Your teacher has the class code. After joining, keep the page link: it is how you get back to your work.</p>
        <form className="panel form" onSubmit={submit}>
          <label className="field">
            <span>Class code</span>
            <input className="code-input" type="text" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="ABC123" maxLength={8} autoFocus autoCapitalize="characters" />
          </label>
          <label className="field">
            <span>Your full name</span>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} dir="auto" maxLength={60} />
          </label>
          {error && (
            <p className="notice bad" role="alert">
              {error}
            </p>
          )}
          <button className="btn primary" disabled={busy}>
            {busy ? "Joining…" : "Join class"}
          </button>
        </form>
      </main>
    </div>
  );
}

export function StudentHome() {
  const { token } = useParams();
  const { data, error } = usePolling(() => api("/me", { token }), 4000, [token]);
  if (!data)
    return (
      <div className="page">
        <StudentBar />
        <main className="wrap narrow">
          {error ? (
            <div className="empty">
              <h2>This link doesn't open a class</h2>
              <p>{error}</p>
              <Link to="/join" className="btn primary">
                Join with a class code
              </Link>
            </div>
          ) : (
            <p className="muted">Loading…</p>
          )}
        </main>
      </div>
    );
  return (
    <div className="page">
      <StudentBar name={data.student.name} />
      <main className="wrap narrow">
        <h1>Hi {data.student.name.split(" ")[0]}</h1>
        <p className="muted">{data.course.name}</p>
        {data.lessons.length === 0 && (
          <div className="empty">
            <h2>Nothing to do yet</h2>
            <p>When your teacher opens a quiz, it shows up here.</p>
          </div>
        )}
        <ul className="lesson-list">
          {data.lessons.map((lesson: any) => (
            <li key={lesson.id}>
              <Link to={`/learn/${token}/lesson/${lesson.id}`} className="lesson-row">
                <strong dir="auto">{lesson.title}</strong>
                {lesson.quizzes_open > 0 && <span className="pill marker">Quiz to take</span>}
                {lesson.help_waiting > 0 && <span className="pill active">Feedback for you</span>}
                {lesson.quizzes_open === 0 && lesson.help_waiting === 0 && <span className="meta">Up to date</span>}
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
