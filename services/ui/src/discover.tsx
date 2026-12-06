import { useRef, useState, type FormEvent } from "react";
import { ArrowRight, ChevronDown, Clock3, Code2, Flag, Laptop, SlidersHorizontal, Sparkles, Target, Users } from "lucide-react";
import { computeLabels, errorMessage, goalLabels, identifier, preferences, tags, type Client, type Goal, type Profile } from "./api";
import { Alert, Busy, IconTile } from "./components";
import { initialPreferences, ResourceFields, tagError } from "./preferences";

const goals = [
  { value: "startup", icon: Target },
  { value: "portfolio", icon: Code2 },
  { value: "course_project", icon: Flag },
] as const;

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

  async function submit(event: FormEvent) {
    event.preventDefault();
    const input = { ...value, interests: tags(interests), skills: tags(skills) };
    const filter = niche.trim();
    const invalid = tagError(input.interests) ?? tagError(input.skills);
    if (invalid || (filter && !identifier.test(filter))) {
      setError(invalid ?? "Use an exact niche ID containing letters, numbers, dots, underscores, colons or hyphens.");
      return;
    }
    const data = { max_ideas: count, ...(filter ? { niche: filter } : {}) };
    const fingerprint = JSON.stringify({ input, data });
    if (pending.current?.fingerprint !== fingerprint) pending.current = { fingerprint, key: crypto.randomUUID() };
    setError("");
    setBusy(true);
    try {
      const saved = profile && JSON.stringify(input) === JSON.stringify(preferences(profile))
        ? profile : await api.saveProfile(input);
      onProfile(saved);
      const accepted = await api.discover(data, pending.current.key);
      onRun(accepted.run_id);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }

  return (
    <>
      <header className="page-heading">
        <h1>Discover opportunities</h1>
        <p>Find evidence-backed ideas that fit what you want to build.</p>
      </header>
      <div className="discover-grid">
        <form className="card discover-form" onSubmit={(event) => void submit(event)}>
          <div className="form-intro"><IconTile icon={Sparkles} tone="violet" /><div><h2>Shape your search</h2><p>Start with your interests and a goal.</p></div></div>
          <fieldset disabled={busy} className="form-fields">
            <label htmlFor="discover-interests">Interests
              <input id="discover-interests" value={interests} onChange={(event) => setInterests(event.target.value)} placeholder="e.g. education, developer tools"
                aria-describedby="interest-help" />
              <span id="interest-help" className="field-hint">Separate with commas. Leave blank to explore broadly.</span>
            </label>
            <fieldset className="choice-fieldset">
              <legend>Objective</legend>
              <div className="goal-options">
                {goals.map(({ value: goal, icon: Icon }) => <label key={goal} className="choice">
                  <input type="radio" name="discover-goal" value={goal} checked={value.goal === goal}
                    onChange={(event) => setValue({ ...value, goal: event.target.value as Goal })} />
                  <span><Icon size={17} aria-hidden="true" />{goalLabels[goal]}</span>
                </label>)}
              </div>
            </fieldset>
            <div className="quantity-row">
              <div><span className="field-label" id="quantity-label">Number of ideas</span>
                <p className="field-hint" id="quantity-help">{count > 2 ? "This run will require your approval." : "Choose how many ideas to explore."}</p></div>
              <div className="counter" role="group" aria-labelledby="quantity-label" aria-describedby="quantity-help">
                <button type="button" aria-label="Fewer ideas" disabled={count === 1} onClick={() => setCount(count - 1)}>−</button>
                <output aria-live="polite">{count}</output>
                <button type="button" aria-label="More ideas" disabled={count === 4} onClick={() => setCount(count + 1)}>+</button>
              </div>
            </div>
            <details className="advanced">
              <summary><SlidersHorizontal size={16} aria-hidden="true" />Advanced preferences<ChevronDown className="disclosure-chevron" size={17} aria-hidden="true" /></summary>
              <div className="stack advanced-fields">
                <label>Skills<input value={skills} onChange={(event) => setSkills(event.target.value)} placeholder="e.g. Python, React" />
                  <span className="field-hint">Separate with commas.</span></label>
                <ResourceFields value={value} onChange={setValue} />
                <label>Niche ID <span className="field-hint">Optional</span><input value={niche} maxLength={128}
                  onChange={(event) => setNiche(event.target.value)} placeholder="Exact ID from a Discover run" /></label>
              </div>
            </details>
          </fieldset>
          {error && <Alert>{error}</Alert>}
          <div className="form-footer">
            <p>{profile ? "Changes to profile preferences are saved when you start." : "Your preferences will be saved with your first run."}</p>
            <button className="button primary discover-submit" disabled={busy}>
              {busy ? <Busy>Starting discovery…</Busy> : <>Discover opportunities <ArrowRight size={17} /></>}
            </button>
          </div>
        </form>
        <aside className="card profile-note" aria-label="Discovery profile">
          <div className="profile-heading"><span className="profile-icon"><Users size={19} /></span><h2>{profile ? "Your profile" : "Discovery profile"}</h2></div>
          <p>{profile ? "These preferences help tailor your ideas." : "Set preferences to make the results a better fit."}</p>
          <dl>
            <div><Clock3 size={17} aria-hidden="true" /><dt>Availability</dt><dd>{value.hours_per_week || 0} hrs/wk</dd></div>
            <div><Laptop size={17} aria-hidden="true" /><dt>Compute</dt><dd>{computeLabels[value.compute]}</dd></div>
            <div><Users size={17} aria-hidden="true" /><dt>Team</dt><dd>{value.team_size || 0} {value.team_size === 1 ? "person" : "people"}</dd></div>
          </dl>
          {tags(skills).length > 0 && <ul className="tags" aria-label="Skills">{tags(skills).slice(0, 6).map((skill) => <li key={skill}>{skill}</li>)}</ul>}
          <button type="button" className="text-button" disabled={busy} onClick={onSettings}>Edit profile <ArrowRight size={14} /></button>
        </aside>
      </div>
    </>
  );
}
