import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ArrowLeft, ArrowRight, Check, Eye, EyeOff, Sparkles } from "lucide-react";
import { errorMessage, goalLabels, saveDraft, signIn, tags, type Client, type Draft, type Session } from "./api";
import { Alert, Brand, Busy } from "./components";
import { initialPreferences, ResourceFields, tagError } from "./preferences";

const rings = Array.from({ length: 9 }, (_, ring) => {
  const latitude = (ring - 4) * Math.PI / 11;
  return Array.from({ length: 16 }, (_, node) => {
    const longitude = node * Math.PI / 8 + ring * 0.17;
    return {
      x: 220 + 140 * Math.cos(latitude) * Math.cos(longitude),
      y: 190 + 135 * Math.sin(latitude) + 27 * Math.sin(longitude) * Math.cos(latitude),
      depth: (1 + Math.sin(longitude)) / 2,
    };
  });
});

function NeuralSphere() {
  return <svg className="neural-sphere" width="440" height="380" viewBox="0 0 440 380" aria-hidden="true" focusable="false">
    <defs><radialGradient id="neural-glow"><stop stopColor="#8b5cf6" stopOpacity=".2" /><stop offset="1" stopColor="#8b5cf6" stopOpacity="0" /></radialGradient></defs>
    <circle cx="220" cy="190" r="187" fill="url(#neural-glow)" />
    <g className="sphere-orbits" fill="none" strokeWidth="1">
      <ellipse cx="220" cy="190" rx="197" ry="74" transform="rotate(-24 220 190)" stroke="#9c7bf0" opacity=".44" />
      <ellipse cx="220" cy="190" rx="187" ry="81" transform="rotate(32 220 190)" stroke="#9c7bf0" opacity=".23" strokeDasharray="3 7" />
      <ellipse cx="220" cy="190" rx="169" ry="156" stroke="#9c7bf0" opacity=".17" />
      <circle cx="60" cy="115" r="3" fill="#c1a9ff" /><circle cx="379" cy="249" r="3.5" fill="#b993ff" />
    </g>
    <g className="sphere-mesh">
      {rings.map((ring, row) => ring.map((point, column) => {
        const next = ring[(column + 1) % ring.length];
        const below = rings[row + 1]?.[column];
        return <g key={`${row}-${column}`} opacity={.22 + point.depth * .62}>
          <path d={`M${point.x},${point.y} L${next.x},${next.y}${below ? ` M${point.x},${point.y} L${below.x},${below.y}` : ""}`} fill="none" stroke="#8666d9" strokeWidth=".85" />
          <circle cx={point.x} cy={point.y} r={column % 5 === 0 ? 2.6 : 1.5} fill={point.depth > .7 ? "#d5c1ff" : "#a279ff"} />
        </g>;
      }))}
    </g>
  </svg>;
}

function AuthFrame({ children }: { children: ReactNode }) {
  return <main className="entry-layout">
    <aside className="entry-visual" aria-label="About IdeAxis">
      <Brand />
      <NeuralSphere />
      <div className="entry-message"><h2>Great ideas deserve<br />better decisions.</h2><p>Discover opportunities. Validate with evidence.</p></div>
    </aside>
    <section className="entry-stage">
      <div className="entry-mobile-brand"><Brand /></div>
      {children}
    </section>
  </main>;
}

const steps = ["Account", "Interests & skills", "Goals & resources"];
const emailPattern = /[a-zA-Z0-9._%+\x2d]+@[a-zA-Z0-9\x2d]+(\.[a-zA-Z0-9\x2d]+)+/;
function Steps({ current }: { current: number }) {
  return <ol className="entry-steps" aria-label="Account setup">
    {steps.map((label, index) => <li key={label} aria-current={index === current ? "step" : undefined}>
      <span className="entry-step-mark" aria-hidden="true">{index < current ? <Check size={14} /> : index + 1}</span>
      <span>{label}{index < current && <span className="sr-only">, complete</span>}</span>
    </li>)}
  </ol>;
}

function PasswordInput({ label, value, onChange, newPassword, id }: {
  label: string; value: string; onChange: (value: string) => void; newPassword: boolean; id: string;
}) {
  const [visible, setVisible] = useState(false);
  return <div className="password-field">
    <label htmlFor={id}>{label}</label>
    <div className="password-input">
      <input id={id} required type={visible ? "text" : "password"} minLength={newPassword ? 12 : 1} maxLength={128}
        autoComplete={newPassword ? "new-password" : "current-password"} value={value} onChange={(event) => onChange(event.target.value)} />
      <button className="icon-button" type="button" aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
        aria-controls={id} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</button>
    </div>
  </div>;
}

export function Auth({ expired, onSession }: { expired: boolean; onSession: (session: Session) => void }) {
  const [register, setRegister] = useState(window.location.hash === "#/sign-up");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const change = () => {
      setRegister(window.location.hash === "#/sign-up");
      setPassword("");
      setConfirmation("");
      setError("");
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => { heading.current?.focus(); }, [register]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    if (register && password !== confirmation) { setError("Passwords must match."); return; }
    pending.current = true;
    setBusy(true);
    setError("");
    try { onSession(await signIn(email.trim().toLowerCase(), password, register)); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { pending.current = false; setBusy(false); }
  }

  return <AuthFrame><div className="entry-card card">
    {register && <Steps current={0} />}
    <h1 ref={heading} tabIndex={-1}>{register ? "Create your account" : "Welcome back"}</h1>
    <p className="entry-description">{register ? "Create an account to save your ideas and evaluations." : expired ? "Your session ended. Sign in to continue." : "Sign in to your IdeAxis workspace."}</p>
    <form className="stack entry-fields" key={String(register)} onSubmit={(event) => void submit(event)}>
      <label>Email<input type="email" required maxLength={254} autoComplete="username"
        pattern={emailPattern.source}
        value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <PasswordInput key={String(register)} label="Password" id="password" value={password} onChange={setPassword} newPassword={register} />
      {register && <><span className="field-hint">Use 12–128 characters.</span>
        <PasswordInput label="Confirm password" id="confirm-password" value={confirmation} onChange={setConfirmation} newPassword /></>}
      <div className="entry-feedback">{error && <Alert>{error}</Alert>}</div>
      <button className="button primary" disabled={busy}>{busy ? <Busy>Please wait…</Busy> : register ? "Create account" : "Sign in"}<ArrowRight size={16} aria-hidden="true" /></button>
    </form>
    <p className="entry-footer">{register ? "Already have an account?" : "New to IdeAxis?"}{" "}
      {busy ? <span>{register ? "Sign in" : "Create an account"}</span> : <a href={register ? "#/login" : "#/sign-up"}>{register ? "Sign in" : "Create an account"}</a>}</p>
  </div></AuthFrame>;
}

export function Onboarding({ draft, api, onComplete, onSignOut }: {
  draft: Draft | null; api: Client; onComplete: () => void; onSignOut: () => Promise<void>;
}) {
  const [step, setStep] = useState(draft ? 2 : 1);
  const [skills, setSkills] = useState(draft?.skills.join(", ") ?? "");
  const [interests, setInterests] = useState(draft?.interests.join(", ") ?? "");
  const [resources, setResources] = useState(initialPreferences);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [step]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    const input = { skills: tags(skills), interests: tags(interests) };
    const invalid = tagError(input.skills) ?? tagError(input.interests);
    if (invalid) { setError(invalid); return; }
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      if (step === 1) { await saveDraft(input); setStep(2); }
      else { await api.saveProfile({ ...resources, ...input }); setStep(3); }
    } catch (cause) { setError(errorMessage(cause)); }
    finally { pending.current = false; setBusy(false); }
  }

  return <AuthFrame><div className="entry-card entry-onboarding card">
    <Steps current={step} />
    <h1 ref={heading} tabIndex={-1}>{step === 1 ? "Tell us about yourself" : step === 2 ? "Define your goals and resources" : "Your workspace is ready"}</h1>
    <p className="entry-description">{step === 1 ? "Your interests personalize recommendations. Skills help assess feasibility."
      : step === 2 ? "Set the scope for ideas you can realistically build." : "Your profile is saved. You can edit it anytime in Settings."}</p>
    {step === 3 ? <button className="button primary entry-complete" onClick={onComplete}>Go to Dashboard <ArrowRight size={16} /></button>
      : <form className="stack entry-fields" key={step} onSubmit={(event) => void submit(event)}>
        {step === 1 ? <>
          <label>Skills and experience<input value={skills} onChange={(event) => setSkills(event.target.value)} placeholder="Python, design, data analysis" /></label>
          <label>Interests and domains<input value={interests} onChange={(event) => setInterests(event.target.value)} placeholder="Education, developer tools" /></label>
          <div className="entry-chips" aria-label="Suggested interests">
            {["Education", "Climate", "Developer tools", "Productivity"].map((item) => {
              const selected = tags(interests).includes(item);
              return <button type="button" key={item} aria-pressed={selected} onClick={() => setInterests(
                (selected ? tags(interests).filter((value) => value !== item) : [...tags(interests), item]).join(", "),
              )}>{item}</button>;
            })}
          </div><span className="field-hint">Separate entries with commas. Both fields are optional.</span>
        </> : <>
          <label>Objective<select value={resources.goal} onChange={(event) => setResources({ ...resources, goal: event.target.value as typeof resources.goal })}>
            {Object.entries(goalLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <ResourceFields value={resources} onChange={setResources} />
        </>}
        <div className="entry-feedback">{error && <Alert>{error}</Alert>}</div>
        <div className="entry-actions">
          {step === 2 && <button type="button" disabled={busy} className="button secondary" onClick={() => { setStep(1); setError(""); }}><ArrowLeft size={16} /> Back</button>}
          <button className="button primary" disabled={busy}>{busy ? <Busy>Saving…</Busy> : step === 1 ? "Continue" : "Save profile"}
            {step === 1 ? <ArrowRight size={16} /> : <Sparkles size={16} />}</button>
        </div>
      </form>}
    {step !== 3 && <button className="text-button entry-signout" disabled={busy} onClick={() => {
      if (pending.current) return;
      pending.current = true;
      setBusy(true);
      void onSignOut().catch((cause: unknown) => setError(errorMessage(cause))).finally(() => { pending.current = false; setBusy(false); });
    }}>Sign out</button>}
  </div></AuthFrame>;
}
