import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api } from "../api";
import { ActionButton, usePolling } from "../ui";
import { KeyGate, TeacherBar } from "./TeacherHome";

const KIND: Record<string, string> = {
  used_before_taught: "Used before it is taught",
  assumed_never_taught: "Assumed, never taught",
  tested_before_taught: "Tested before it is taught",
  tested_never_taught: "Tested, never taught",
  taught_twice: "Taught in two courses",
  taught_not_tested: "Taught, never tested",
};
const ACTION: Record<string, string> = {
  reorder: "Reorder",
  add_bridge: "Add a bridge",
  move_topic: "Move a topic",
  add_assessment: "Add an assessment",
  merge_or_coordinate: "Coordinate two courses",
  add_prerequisite: "Add a prerequisite",
};
const DOC: Record<string, string> = { lecture: "lecture", assignment: "assignment", lab: "lab", exam: "exam", syllabus: "syllabus" };

type Ref = { doc_id: number; course: string; course_name: string; semester: number; kind: string; title: string; at: number; where?: string };

/** Where on the program's timeline a skill is used and where it is taught. */
function Timeline({ used, taught, last }: { used?: Ref; taught?: Ref | null; last: number }) {
  const left = (at: number) => `${((at - 1) / last) * 100}%`;
  return (
    <div className="cu-line" aria-hidden="true">
      {Array.from({ length: last }, (_, i) => (
        <span key={i} className="cu-sem" style={{ left: `${(i / last) * 100}%`, width: `${100 / last}%` }}>
          Semester {i + 1}
        </span>
      ))}
      {used && taught && <span className="cu-gap" style={{ left: left(Math.min(used.at, taught.at)), width: `${(Math.abs(taught.at - used.at) / last) * 100}%` }} />}
      {used && <span className="cu-dot used" style={{ left: left(used.at) }} />}
      {taught && <span className="cu-dot taught" style={{ left: left(taught.at) }} />}
    </div>
  );
}

function RefLine({ label, item, tone }: { label: string; item: Ref; tone: string }) {
  return (
    <p className="cu-ref">
      <span className={`cu-key ${tone}`} />
      <span className="muted">{label}</span>
      <strong>{item.course}</strong>
      <span dir="auto">
        {item.title}
        {item.where ? ` (${item.where})` : ""}
      </span>
      <span className="meta">
        {DOC[item.kind] ?? item.kind}, semester {item.semester}
      </span>
    </p>
  );
}

function Finding({ item, last, refresh }: { item: any; last: number; refresh: () => Promise<void> }) {
  const decide = async (status: string) => {
    await api(`/curriculum/findings/${item.id}`, { json: { status } });
    await refresh();
  };
  const first = item.evidence[0];
  return (
    <article className={`cu-finding pr-${item.priority} st-${item.status}`}>
      <header>
        <span className={`pill ${item.priority === "high" ? "open" : item.priority === "medium" ? "marker" : ""}`}>{item.priority} priority</span>
        <span className="cu-kind">{KIND[item.kind] ?? item.kind}</span>
        <span className="grow" />
        <span className="meta">Confidence: {item.confidence}</span>
        {item.status === "approved" && <span className="pill resolved">Approved</span>}
        {item.status === "dropped" && <span className="pill">Dropped</span>}
      </header>
      <h3 dir="auto">{item.title}</h3>
      <p dir="auto">{item.finding}</p>
      {first.kind !== "taught_twice" && <Timeline used={first.used} taught={first.taught} last={last} />}
      <details className="fx-more cu-more">
        <summary>
          Evidence: {item.evidence.length} skill{item.evidence.length === 1 ? "" : "s"}, {new Set(item.evidence.flatMap((e: any) => [e.used?.title, e.taught?.title, ...(e.places ?? []).map((x: Ref) => x.title)]).filter(Boolean)).size} documents
        </summary>
        <div className="cu-evidence">
        {item.evidence.map((e: any, i: number) => (
          <div key={i} className="cu-ev">
            <p className="cu-skill">
              Skill: <strong>{e.skill}</strong>
            </p>
            {e.kind === "taught_twice" ? (
              e.places.map((place: Ref, n: number) => <RefLine key={n} label="Taught in" item={place} tone="taught" />)
            ) : (
              <>
                <RefLine label={e.kind.startsWith("tested") ? "Tested in" : e.kind === "taught_not_tested" ? "Taught in" : "Used in"} item={e.used} tone={e.kind === "taught_not_tested" ? "taught" : "used"} />
                {e.taught ? <RefLine label="First taught in" item={e.taught} tone="taught" /> : e.kind !== "taught_not_tested" && <p className="cu-ref none">Not taught in any document that was read</p>}
              </>
            )}
          </div>
        ))}
      </div>
      </details>
      <div className="cu-proposal">
        <span className="cu-action">{ACTION[item.action] ?? "Proposal"}</span>
        <p dir="auto">{item.proposal}</p>
      </div>
      {item.status === "pending" ? (
        <div className="row">
          <ActionButton onAct={() => decide("approved")} working="Saving…">
            Approve
          </ActionButton>
          <ActionButton kind="ghost" onAct={() => decide("dropped")} working="Saving…">
            Drop
          </ActionButton>
        </div>
      ) : (
        <ActionButton kind="quiet" onAct={() => decide("pending")}>
          Undo
        </ActionButton>
      )}
    </article>
  );
}

function Map({ view }: { view: any }) {
  const semesters = [...new Set(view.map.courses.map((c: any) => c.semester))].sort() as number[];
  const flagged = new Set<number>();
  view.findings.forEach((f: any) => f.evidence.forEach((e: any) => [e.used, e.taught, ...(e.places ?? [])].forEach((r: Ref | null) => r && flagged.add(r.doc_id))));
  return (
    <div className="cu-map">
      {semesters.map((semester) => (
        <section key={semester} className="cu-col">
          <h3>Semester {semester}</h3>
          {view.map.courses
            .filter((c: any) => c.semester === semester)
            .map((course: any) => (
              <details key={course.code} className="cu-course" open={course.lectures > 0 && semesters.length < 2}>
                <summary>
                  <strong>{course.code}</strong>
                  <span dir="auto">{course.name}</span>
                  <span className="meta">{course.lectures ? `${course.lectures} lectures, ${course.assessments} sheets` : `syllabus, ${course.units.length} topics`}</span>
                  {course.units.some((u: any) => flagged.has(u.doc_id)) && <span className="cu-flag" title="Named in a finding" />}
                </summary>
                <ol>
                  {course.units.map((unit: any, i: number) => (
                    <li key={i} className={flagged.has(unit.doc_id) ? "flagged" : ""}>
                      <span dir="auto">{unit.title}</span>
                      <span className="cu-skills" dir="auto">
                        {unit.skills.join(" · ")}
                      </span>
                    </li>
                  ))}
                </ol>
              </details>
            ))}
        </section>
      ))}
    </div>
  );
}

export default function Curriculum() {
  const { id } = useParams();
  const [locked, setLocked] = useState(false);
  const { data, error, refresh } = usePolling<any>(
    async () => {
      try {
        if (id) return await api(`/curriculum/${id}`);
        const list = await api("/curriculum");
        return list.programs.length ? await api(`/curriculum/${list.programs[0].id}`) : { empty: true };
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) setLocked(true);
        throw e;
      }
    },
    5000,
    [id, locked],
  );
  if (locked && !data)
    return (
      <div className="page">
        <TeacherBar />
        <main className="wrap">
          <KeyGate onDone={() => setLocked(false)} />
        </main>
      </div>
    );
  if (!data)
    return (
      <div className="page">
        <TeacherBar />
        <main className="wrap">{error ? <p className="notice bad">{error}</p> : <p className="muted">Loading…</p>}</main>
      </div>
    );
  if (data.empty)
    return (
      <div className="page">
        <TeacherBar crumb={{ label: "Curriculum" }} />
        <main className="wrap">
          <div className="empty">
            <h2>No program has been read yet</h2>
            <p>
              List a program's syllabi, lectures, assignments and exams in a manifest, then run <code className="code">python -m app.curriculum build manifest.json</code> in the backend folder.
            </p>
            <Link to="/teach" className="btn ghost">
              Back to my classes
            </Link>
          </div>
        </main>
      </div>
    );
  const { stats, findings } = data;
  const last = Math.max(1, ...data.map.courses.map((c: any) => c.semester));
  const pending = findings.filter((f: any) => f.status === "pending").length;
  const approved = findings.filter((f: any) => f.status === "approved").length;
  return (
    <div className="page">
      <TeacherBar crumb={{ label: "Curriculum" }} />
      <main className="wrap cu">
        <h1 dir="auto">{data.program.name}</h1>
        <p className="muted">{data.note}</p>
        <div className="cu-stats">
          {[
            [stats.courses, "courses"],
            [stats.documents, "documents read"],
            [stats.pages, "pages"],
            [stats.skills, "skills mapped"],
            [findings.length, "findings"],
          ].map(([n, label]) => (
            <div key={label as string}>
              <strong>{n ?? "…"}</strong>
              <span>{label}</span>
            </div>
          ))}
        </div>
        {data.program.status !== "ready" && <p className="notice">The agents are still {data.program.status} this program.</p>}

        <h2 className="section-title">
          What the agents found
          {findings.length > 0 && (
            <span className="meta">
              {" "}
              {pending} waiting, {approved} approved
            </span>
          )}
        </h2>
        <p className="muted">Each finding rests on the documents named under it. A course lead approves or drops every proposal.</p>
        {findings.map((item: any) => (
          <Finding key={item.id} item={item} last={last} refresh={refresh} />
        ))}

        <h2 className="section-title">The curriculum as the agents read it</h2>
        <p className="muted">Open a course to see its units and the skills each one teaches. A red mark means a finding names it.</p>
        <Map view={data} />
      </main>
    </div>
  );
}
