import { useRef, useState, type FormEvent } from "react";
import { ArrowRight, Clock3, Code2, Gamepad2, GraduationCap, HeartPulse, Laptop, Leaf, Sparkles, Target } from "lucide-react";
import { errorMessage, goalLabels, identifier, preferences, tags, type Client, type Goal, type Profile } from "./api";
import { Alert, Busy } from "./components";
import { EvaluationBackground, EvaluationHeading, EvaluationOrbit } from "./evaluation-design";
import { initialPreferences, tagError } from "./preferences";

const categories = [
  { label: "Productivity", icon: Laptop },
  { label: "Health & Wellness", terms: "Health, Wellness", icon: HeartPulse },
  { label: "Education", icon: GraduationCap },
  { label: "Sustainability", icon: Leaf },
  { label: "Entertainment", icon: Gamepad2 },
];

export function Discover({ api, profile, onProfile, onRun, onSettings }: {
  api: Client; profile: Profile | null; onProfile: (profile: Profile) => void;
  onRun: (id: string) => void; onSettings: () => void;
}) {
  const [value, setValue] = useState(profile ? preferences(profile) : initialPreferences);
  const [interests, setInterests] = useState(value.interests.join(", "));
  const [skills, setSkills] = useState(value.skills.join(", "));
  const [count, setCount] = useState(2);
  const [niche, setNiche] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ fingerprint: string; key: string }>();
  const sending = useRef(false);
  const interestTags = tags(interests);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.current) return;
    const input = { ...value, interests: interestTags, skills: tags(skills) };
    const filter = niche.trim();
    const invalid = tagError(input.interests) ?? tagError(input.skills);
    if (invalid || (filter && !identifier.test(filter))) {
      setError(invalid ?? "Enter an exact niche ID using letters, numbers, dots, underscores, colons, or hyphens.");
      return;
    }
    const data = { max_ideas: count, ...(filter ? { niche: filter } : {}) };
    const fingerprint = JSON.stringify({ input, data });
    if (pending.current?.fingerprint !== fingerprint) pending.current = { fingerprint, key: crypto.randomUUID() };
    sending.current = true;
    setError("");
    setBusy(true);
    try {
      const saved = profile && JSON.stringify(input) === JSON.stringify(preferences(profile))
        ? profile : await api.saveProfile(input);
      onProfile(saved);
      onRun((await api.discover(data, pending.current.key)).run_id);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { sending.current = false; setBusy(false); }
  }

  return <div className="evaluation-page discover-page">
    <EvaluationBackground />
    <div className="discover-hero">
      <EvaluationHeading description="Explore evidence-backed opportunities tailored to your goals, skills, and available development time.">Discover <em>Ideas</em></EvaluationHeading>
      <EvaluationOrbit />
    </div>
    <form className="evaluation-form" onSubmit={(event) => void submit(event)}>
      <div className="discover-console">
        <fieldset disabled={busy} className="evaluation-fields">
          <div className="discover-preferences">
            <label><span><Target />Evaluation goal</span><select value={value.goal} onChange={(event) => setValue({ ...value, goal: event.target.value as Goal })}>
              {Object.entries(goalLabels).map(([goal, label]) => <option key={goal} value={goal}>{label}</option>)}
            </select></label>
            <label><span><Code2 />My skills</span><input value={skills} onChange={(event) => setSkills(event.target.value)} placeholder="e.g. Python, Web development" /></label>
            <label><span><Clock3 />Development hours per week</span><input required type="number" min={0} max={168} step="any"
              value={Number.isNaN(value.hours_per_week) ? "" : value.hours_per_week}
              onChange={(event) => setValue({ ...value, hours_per_week: event.target.valueAsNumber })} /></label>
          </div>
          <label className="discover-interest"><span><Sparkles />Areas of interest <small>Optional</small></span>
            <input value={interests} onChange={(event) => setInterests(event.target.value)} placeholder="e.g. education, developer tools" />
          </label>
          <div className="discover-options">
            <div><label htmlFor="idea-count">Number of ideas</label>
              <select id="idea-count" value={count} onChange={(event) => setCount(Number(event.target.value))} aria-describedby="count-note">
                {[1, 2, 3, 4].map((number) => <option key={number}>{number}</option>)}
              </select>
            </div>
            <details className="discover-filter"><summary>Specific niche <small>Optional</small></summary>
              <label>Niche ID<input value={niche} maxLength={128} onChange={(event) => setNiche(event.target.value)} placeholder="Exact niche ID" /></label>
              <small>Use an ID from a previous run. Leave blank to explore across niches.</small>
            </details>
            <button type="button" className="text-button" onClick={onSettings}>Edit profile</button>
          </div>
          <p id="count-note" className="field-hint">{count > 2 ? "This run will require your approval." : "Changes to these preferences are saved when you start."}</p>
        </fieldset>
        {error && <Alert>{error}</Alert>}
        <button className="button evaluation-primary discover-primary" disabled={busy}>
          {busy ? <Busy>Starting discovery…</Busy> : <><Sparkles size={21} />Discover Ideas <ArrowRight size={19} /></>}
        </button>
      </div>
      <fieldset className="evaluation-fields opportunity-topics" disabled={busy}>
        <legend>Explore an opportunity area</legend>
        <div>{categories.map(({ label, icon: Icon, ...topic }) => {
          const entries = tags("terms" in topic ? topic.terms ?? label : label);
          const selected = entries.every((entry) => interestTags.some((term) => term.toLowerCase() === entry.toLowerCase()));
          return <button type="button" key={label} aria-pressed={selected} onClick={() => {
            const matching = new Set(entries.map((entry) => entry.toLowerCase()));
            const others = interestTags.filter((entry) => !matching.has(entry.toLowerCase()));
            setInterests((selected ? others : [...others, ...entries]).join(", "));
          }}><Icon size={18} />{label}</button>;
        })}</div>
      </fieldset>
    </form>
  </div>;
}
