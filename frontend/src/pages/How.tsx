import { Link } from "react-router-dom";
import { Logo } from "../ui";

const FLOW = [
  {
    event: "Quiz closed",
    stage: "Observe, decide",
    text: "The Grader marks every answer and looks at which wrong answers students gave together. Shared patterns become named misconceptions; scattered slips are left out. The Curriculum Analyst then searches the slides and says which slide caused each one, and how: never explained, no example, wording that can be misread.",
    agents: [["Orchestrator", "a-orch"], ["Grader", "a-grader"], ["Curriculum Analyst", "a-analyst"]],
  },
  {
    event: "Causes found",
    stage: "Act (draft)",
    text: "The Content Generator writes the missing slide and where it goes, a note for the students who made that mistake with three practice questions, and a follow-up quiz in which every question has one answer that only a student still holding the misconception would pick. It reads class memory first to choose a teaching approach.",
    agents: [["Content Generator", "a-gen"], ["Memory", "a-memory"]],
  },
  {
    event: "Teacher decides",
    stage: "Human in the loop",
    text: "Every item waits. The teacher approves it, edits it, sends it back with a note for a rewrite, or drops it. Nothing reaches a student before that.",
    agents: [["Teacher", "a-teacher"]],
  },
  {
    event: "All items decided",
    stage: "Act (deliver)",
    text: "Approved slides go into the deck. The Student Tutor gives each affected student the note for their own mistake, opening with the answers they actually gave, and answers their questions. The follow-up quiz opens.",
    agents: [["Orchestrator", "a-orch"], ["Student Tutor", "a-tutor"]],
  },
  {
    event: "Follow-up closed",
    stage: "Check, repeat",
    text: "The Grader measures each misconception again. If enough of the struggling students recovered, it is fixed and the result is saved to memory. If not, the loop runs again for those students with an approach that has not been tried, up to three rounds. After that, the students are handed to the teacher by name.",
    agents: [["Orchestrator", "a-orch"], ["Grader", "a-grader"], ["Memory", "a-memory"]],
  },
];

export default function How() {
  return (
    <div className="page">
      <header className="topbar">
        <Link to="/" className="plain">
          <Logo />
        </Link>
        <Link to="/teach" className="btn primary">
          Open the teacher view
        </Link>
      </header>
      <main className="wrap narrow how">
        <h1>How Loopwise works</h1>
        <p className="lede">Five agents and one rule: observe, decide, act, check, and repeat until students understand. Each step starts from an event, and the Orchestrator picks which agent runs next.</p>

        <h2>What happens after a quiz</h2>
        <ol className="flow">
          {FLOW.map((step) => (
            <li key={step.event}>
              <div className="event">
                {step.event}
                <small>{step.stage}</small>
              </div>
              <div className="does">
                <p>{step.text}</p>
                <div className="who">
                  {step.agents.map(([name, cls]) => (
                    <span key={name} className={`agent-chip ${cls}`}>
                      {name}
                    </span>
                  ))}
                </div>
              </div>
            </li>
          ))}
        </ol>

        <h2>Why this is an agent and not a dashboard</h2>
        <table className="compare">
          <thead>
            <tr>
              <th>An analytics tool</th>
              <th>Loopwise</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Says students are weak on a topic</td>
              <td>Names the wrong belief and writes the explanation that was missing</td>
            </tr>
            <tr>
              <td>Suggests reviewing the material</td>
              <td>Points to the slide and drafts the new one, ready to approve</td>
            </tr>
            <tr>
              <td>Gives students a score</td>
              <td>Gives each student help for the answer they actually gave</td>
            </tr>
            <tr>
              <td>Stops at the report</td>
              <td>Re-tests, measures, and tries another approach if the first one missed</td>
            </tr>
          </tbody>
        </table>

        <h2>How the result is measured</h2>
        <p>
          One number is used before and after: the share of the class that does not hold a misconception. A fix counts as working when at least 65% of the students who were struggling answer the follow-up
          questions on it correctly.
        </p>

        <h2>About the simulated class</h2>
        <p>
          For demos, simulated students answer the quizzes. Each one holds hidden misconceptions that the agents never read; the agents see only the answers, as they would with a real class. Most simulated
          students who receive help learn from it, and one misconception is set to resist the first approach, so the retry is visible. Real students can join the same class with the class code.
        </p>
      </main>
    </div>
  );
}
