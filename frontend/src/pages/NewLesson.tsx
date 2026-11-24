import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { TeacherBar } from "./TeacherHome";

export default function NewLesson() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [courses, setCourses] = useState<any[]>([]);
  const [courseId, setCourseId] = useState(params.get("course") ?? "new");
  const [courseName, setCourseName] = useState("");
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"file" | "text">("file");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/teacher")
      .then((d) => setCourses(d.courses))
      .catch(() => {});
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (!title.trim()) return setError("Give the lesson a title.");
    if (mode === "file" && !file) return setError("Choose the file with your slides.");
    if (mode === "text" && !text.trim()) return setError("Paste the lesson text.");
    const form = new FormData();
    form.set("title", title);
    if (courseId === "new") form.set("course_name", courseName || "My class");
    else form.set("course_id", courseId);
    if (mode === "file" && file) form.set("file", file);
    else form.set("text", text);
    setBusy(true);
    try {
      const { lesson_id } = await api("/lessons", { form });
      navigate(`/teach/lesson/${lesson_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't create the lesson.");
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <TeacherBar crumb={{ label: "New lesson" }} />
      <main className="wrap narrow">
        <h1>New lesson</h1>
        <p className="muted">Upload what you teach from. Each page or slide becomes one slide the agents can point to.</p>
        <form className="panel form" onSubmit={submit}>
          <label className="field">
            <span>Class</span>
            <select value={courseId} onChange={(e) => setCourseId(e.target.value)}>
              {courses.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
              <option value="new">A new class</option>
            </select>
          </label>
          {courseId === "new" && (
            <label className="field">
              <span>Class name</span>
              <input type="text" value={courseName} onChange={(e) => setCourseName(e.target.value)} placeholder="CS101, section B" />
            </label>
          )}
          <label className="field">
            <span>Lesson title</span>
            <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Loops in Python" dir="auto" />
          </label>
          <div className="field">
            <span>Material</span>
            <div className="seg" role="tablist">
              <button type="button" role="tab" aria-selected={mode === "file"} className={mode === "file" ? "on" : ""} onClick={() => setMode("file")}>
                Upload a file
              </button>
              <button type="button" role="tab" aria-selected={mode === "text"} className={mode === "text" ? "on" : ""} onClick={() => setMode("text")}>
                Paste text
              </button>
            </div>
            {mode === "file" ? (
              <label className="drop">
                <input type="file" accept=".pdf,.pptx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                <strong>{file ? file.name : "Choose a PDF, PowerPoint (.pptx), or text file"}</strong>
                <span>{file ? `${Math.max(1, Math.round(file.size / 1024))} KB` : "Up to 25 MB. Scanned PDFs have no text to read."}</span>
              </label>
            ) : (
              <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} dir="auto" placeholder={"Paste your notes. Put --- on its own line between slides, or use # headings."} />
            )}
          </div>
          {error && (
            <p className="notice bad" role="alert">
              {error}
            </p>
          )}
          <button className="btn primary" disabled={busy}>
            {busy ? "Reading the material…" : "Create lesson"}
          </button>
        </form>
      </main>
    </div>
  );
}
