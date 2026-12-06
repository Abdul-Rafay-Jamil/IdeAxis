import { useEffect, useState, type FormEvent } from "react";
import { computeLabels, errorMessage, goalLabels, preferences, tags, type Client, type Preferences, type Profile } from "./api";
import { Alert, Busy } from "./components";

export const initialPreferences: Preferences = {
  interests: [], skills: [], goal: "portfolio", hours_per_week: 8, weeks_available: 8, team_size: 1, compute: "laptop",
};

export function ResourceFields({ value, onChange }: { value: Preferences; onChange: (value: Preferences) => void }) {
  return <div className="resource-grid">
    <label>Hours per week<input required type="number" min="0" max="168" step="any" value={Number.isNaN(value.hours_per_week) ? "" : value.hours_per_week}
      onChange={(event) => onChange({ ...value, hours_per_week: event.target.valueAsNumber })} /></label>
    <label>Weeks available<input required type="number" min="1" max="104" value={Number.isNaN(value.weeks_available) ? "" : value.weeks_available}
      onChange={(event) => onChange({ ...value, weeks_available: event.target.valueAsNumber })} /></label>
    <label>Team size<input required type="number" min="1" max="20" value={Number.isNaN(value.team_size) ? "" : value.team_size}
      onChange={(event) => onChange({ ...value, team_size: event.target.valueAsNumber })} /></label>
    <label>Compute<select value={value.compute} onChange={(event) => onChange({ ...value, compute: event.target.value as Preferences["compute"] })}>
      {Object.entries(computeLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
  </div>;
}

export function tagError(values: string[]): string | undefined {
  if (values.length > 50 || values.some((value) => value.length > 256)) {
    return "Use up to 50 entries, with at most 256 characters per entry.";
  }
}

export function ProfileEditor({ api, current, onSave, onDirtyChange }: {
  api: Client; current: Profile | null; onSave: (profile: Profile) => void; onDirtyChange: (dirty: boolean) => void;
}) {
  const [value, setValue] = useState(current ? preferences(current) : initialPreferences);
  const [interests, setInterests] = useState(value.interests.join(", "));
  const [skills, setSkills] = useState(value.skills.join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const saved = current ? preferences(current) : initialPreferences;
  const dirty = JSON.stringify(value) !== JSON.stringify(saved)
    || interests !== saved.interests.join(", ") || skills !== saved.skills.join(", ");
  useEffect(() => {
    onDirtyChange(dirty);
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, onDirtyChange]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const input = { ...value, interests: tags(interests), skills: tags(skills) };
    const invalid = tagError(input.interests) ?? tagError(input.skills);
    if (invalid) { setError(invalid); return; }
    setError("");
    setBusy(true);
    try {
      const profile = await api.saveProfile(input);
      setValue(preferences(profile));
      setInterests(profile.interests.join(", "));
      setSkills(profile.skills.join(", "));
      onSave(profile);
      setConfirmation("Preferences saved.");
    }
    catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }

  return <form className="stack settings-form" onSubmit={(event) => void submit(event)}>
    <fieldset className="stack" disabled={busy}>
    <label>Project goal<select value={value.goal} onChange={(event) => setValue({ ...value, goal: event.target.value as Preferences["goal"] })}>
      {Object.entries(goalLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    <label>Interests <span className="field-hint">Separate with commas</span>
      <input value={interests} onChange={(event) => setInterests(event.target.value)} placeholder="Education, developer tools" /></label>
    <label>Skills <span className="field-hint">Separate with commas</span>
      <input value={skills} onChange={(event) => setSkills(event.target.value)} placeholder="Python, React" /></label>
    <ResourceFields value={value} onChange={setValue} />
    </fieldset>
    {error && <Alert>{error}</Alert>}
    <div className="records-actions">
      <button className="button primary" disabled={busy || (!dirty && !!current)}>{busy ? <Busy>Saving…</Busy> : "Save preferences"}</button>
      <span role="status" className="muted">{dirty ? "Unsaved changes" : confirmation}</span>
    </div>
  </form>;
}
