import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Check, ChevronDown, Zap } from "lucide-react";
import { errorMessage, goalLabels, type Client, type Profile } from "./api";
import { Alert, Busy } from "./components";
import { EvaluationBackground, EvaluationHeading, EvaluationOrbit } from "./evaluation-design";

const dimensions = ["Demand and pain", "Competition", "Differentiation", "Feasibility", "Risk", "Learning and portfolio value"];
const stages = [
  ["Submit idea", "Describe what you want to build."],
  ["Analyze", "Evaluate all six scoring dimensions."],
  ["Generate verdict", "Apply the verdict rules to the available evidence."],
  ["View results", "Review the decision and its rationale."],
];

export function Validate({ api, profile, onRun, onSettings }: {
  api: Client; profile: Profile | null; onRun: (id: string) => void; onSettings: () => void;
}) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [audience, setAudience] = useState("");
  const [problem, setProblem] = useState("");
  const [context, setContext] = useState("");
  const [clarifying, setClarifying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(false);
  const pending = useRef<{ fingerprint: string; key: string }>();
  const clarification = useRef<HTMLInputElement>(null);
  useEffect(() => { if (clarifying) clarification.current?.focus(); }, [clarifying]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (active.current || !profile) return;
    const name = title.trim();
    const text = description.trim();
    if (!name || !text) { setError("Enter a title and describe your idea."); return; }
    if (!clarifying && text.length < 80 && !audience.trim() && !problem.trim()) {
      setClarifying(true);
      setError("");
      return;
    }
    const ideaText = [text, audience.trim() && `Target audience: ${audience.trim()}`,
      problem.trim() && `Problem: ${problem.trim()}`, context.trim() && `Additional context: ${context.trim()}`].filter(Boolean).join("\n\n");
    if (Array.from(ideaText).length > 4096) { setError("Keep the description and optional context to 4,096 characters in total."); return; }
    const payload = { title: name, idea_text: ideaText };
    const fingerprint = JSON.stringify(payload);
    if (pending.current?.fingerprint !== fingerprint) pending.current = { fingerprint, key: crypto.randomUUID() };
    active.current = true;
    setBusy(true);
    setError("");
    try { onRun((await api.validate(payload, pending.current.key)).run_id); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { active.current = false; setBusy(false); }
  }

  const contextFields = <>
    <label>{clarifying ? "Who would use this idea?" : "Target audience"} <small>Optional</small>
      <input ref={clarification} value={audience} onChange={(event) => setAudience(event.target.value)} maxLength={256} /></label>
    <label>{clarifying ? "What problem would it solve for them?" : "Problem it solves"} <small>Optional</small>
      <input value={problem} onChange={(event) => setProblem(event.target.value)} maxLength={512} /></label>
    <label>Additional context <small>Optional</small>
      <textarea value={context} onChange={(event) => setContext(event.target.value)} maxLength={1024} rows={2} /></label>
  </>;

  return <div className="evaluation-page validate-page">
    <EvaluationBackground />
    <EvaluationHeading description="Assess your idea with evidence and structured analysis across six dimensions.">Validate an <em>Idea</em></EvaluationHeading>
    <div className="validate-layout">
      <form className="evaluation-form validate-form" onSubmit={(event) => void submit(event)}>
        {!profile && <Alert>Save your profile before starting an evaluation.</Alert>}
        <fieldset disabled={busy} className="evaluation-fields stack">
          <label>Idea title<input required maxLength={256} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Study planner for first-year students" /></label>
          <label>Idea description<textarea required rows={4} maxLength={4096} value={description}
            onChange={(event) => setDescription(event.target.value)} placeholder="Describe the idea and how it would work." /></label>
          {clarifying ? <section className="validate-context">
            <h2>Help clarify the idea</h2><p className="field-hint">A specific audience and problem help narrow the evidence search. You can continue without them.</p>
            <div className="validate-context-grid">{contextFields}</div>
          </section> : <details className="validate-context">
            <summary>Audience, problem, and context <ChevronDown size={15} /></summary>
            <div className="validate-context-grid">{contextFields}</div>
          </details>}
        </fieldset>
        <section aria-labelledby="dimensions-heading" className="validate-dimensions">
          <h2 id="dimensions-heading">Evaluation dimensions</h2>
          <ul>{dimensions.map((dimension) => <li key={dimension}><Check size={15} aria-hidden="true" />{dimension}</li>)}</ul>
        </section>
        <div className="validate-profile">
          {profile && <p><strong>{goalLabels[profile.goal]}</strong> · {profile.hours_per_week} hours/week{profile.skills.length ? ` · ${profile.skills.slice(0, 3).join(", ")}` : ""}</p>}
          <button type="button" className="text-button" disabled={busy} onClick={onSettings}>{profile ? "Edit profile" : "Set up profile"}</button>
        </div>
        {error && <Alert>{error}</Alert>}
        <button className="button evaluation-primary validate-primary" disabled={busy || !profile}>
          {busy ? <Busy>Starting evaluation…</Busy> : <><Zap size={19} />Validate an Idea <ArrowRight size={17} /></>}
        </button>
      </form>
      <aside className="validate-status" aria-labelledby="validate-status-heading">
        <EvaluationOrbit />
        <h2 id="validate-status-heading">Evaluation Status</h2>
        <p>Ready to submit an idea</p>
        <ol>{stages.map(([label, detail], index) => <li key={label} aria-current={index === 0 ? "step" : undefined}><strong>{label}</strong><span>{detail}</span></li>)}</ol>
      </aside>
    </div>
  </div>;
}
