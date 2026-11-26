import { Link } from "react-router-dom";
import { Logo } from "../ui";

const STEPS = [
  { name: "Teach", text: "Upload your slides." },
  { name: "Quiz", text: "Students answer." },
  { name: "Diagnose", text: "Find the mistake and the slide behind it." },
  { name: "Fix", text: "A new slide in your deck's style. You approve." },
  { name: "Check", text: "Re-test. Try another way if it missed." },
];

export default function Landing() {
  return (
    <div className="landing">
      <header className="topbar">
        <Logo />
        <div className="row">
          <Link to="/how" className="btn quiet">
            How it works
          </Link>
          <Link to="/join" className="btn ghost">
            Join a class
          </Link>
        </div>
      </header>
      <main className="landing-main">
        <div className="landing-copy">
          <h1>A grade tells you who got it wrong. This tells you why, and fixes it.</h1>
          <p className="lede">
            AI agents find the misconception behind the wrong answers, trace it to your slide, add the missing slide to your deck, and re-test the class. You approve everything.
          </p>
          <div className="landing-actions">
            <Link to="/teach" className="btn primary big">
              I'm teaching
            </Link>
            <Link to="/join" className="btn ghost big">
              I'm a student
            </Link>
          </div>
        </div>
        <div className="marked-paper" aria-hidden="true">
          <p className="paper-q">Q4. What is the last number printed?</p>
          <pre>{"for i in range(1, 6):\n    print(i)"}</pre>
          <p className="paper-answer">
            <span className="struck">6</span>
            <span className="cross">✗</span>
          </p>
          <div className="margin-note">
            <strong>18 of 30 wrote 6.</strong> Slide 5 says “counts from start to stop” and never shows the output. New slide drafted for before slide 6.
          </div>
        </div>
      </main>
      <ol className="loop-strip">
        {STEPS.map((step, index) => (
          <li key={step.name}>
            <span className="strip-n">{index + 1}</span>
            <strong>{step.name}</strong>
            <span>{step.text}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
