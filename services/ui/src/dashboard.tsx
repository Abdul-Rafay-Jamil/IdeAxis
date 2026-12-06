import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Activity, ArrowRight, Clock3, FlaskConical, Sparkles, UserRound } from "lucide-react";
import { decisionLabel, errorMessage, goalLabels, terminal, workflowLabels, type Client, type IdeaSummary, type Profile, type RunSummary } from "./api";
import { Alert, Badge, Busy } from "./components";
import { Orbit } from "./orbit";

const day = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" });
const newest = (item: IdeaSummary) => item.updated_at ?? item.created_at;
const runLink = (run: RunSummary) => `#/${run.workflow === "discover" ? "discover" : "dashboard"}/run/${run.run_id}`;

export function ShortDate({ value }: { value: string }) {
  const date = new Date(value);
  return <time dateTime={value}>{day.format(date)}</time>;
}

function useList<T>(load: (signal: AbortSignal) => Promise<{ items: T[] }>, refresh: number) {
  const [items, setItems] = useState<T[]>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    load(abort.signal).then((result) => { if (!abort.signal.aborted) setItems(result.items); })
      .catch((cause: unknown) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [load, retry, refresh]);
  return { items, error, retry: () => { setError(""); setRetry((value) => value + 1); } };
}

function ListState({ error, retry, pending, children }: {
  error: string; retry: () => void; pending: boolean; children: ReactNode;
}) {
  if (error) return <><Alert>{error}</Alert><button className="text-button" onClick={retry}>Try again</button></>;
  if (pending) return <p role="status" className="muted"><Busy>Loading…</Busy></p>;
  return children;
}

function IdeasList({ ideas, onIdea }: { ideas: IdeaSummary[]; onIdea: (id: string) => void }) {
  return ideas.length ? <ul className="orbital-list">{ideas.map((entry) => <li key={entry.idea.id}>
    <button type="button" onClick={() => onIdea(entry.idea.id)} className="orbital-idea">
      <span className="orbital-idea-title">{entry.idea.title}</span>
      <span className="orbital-meta">{entry.latest_decision && <strong>{decisionLabel(entry.latest_decision)}</strong>}<ShortDate value={newest(entry)} /></span>
    </button>
  </li>)}</ul> : <p className="muted">No ideas yet. Discover opportunities or validate an idea to start your history.</p>;
}

function ActiveRun({ run, title, onFinished }: { run: RunSummary; title: string; onFinished: () => void }) {
  const [event, setEvent] = useState<{ status: RunSummary["status"]; message?: string }>();
  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    const stream = new EventSource(`/api/runs/${encodeURIComponent(run.run_id)}/events`);
    stream.addEventListener("progress", (message: MessageEvent<string>) => {
      try {
        const { status, message: detail } = JSON.parse(message.data) as { status: RunSummary["status"]; message?: string };
        setEvent({ status, message: detail });
        if (terminal(status)) { stream.close(); onFinished(); }
      } catch { /* Ignore malformed event frames. */ }
    });
    stream.onerror = () => { stream.close(); };
    return () => stream.close();
  }, [onFinished, run.run_id]);
  const status = event?.status ?? run.status;
  return <div className="orbital-active">
    <strong>{title}</strong><Badge status={status} />
    {event?.message && <p className="muted" aria-live="polite">{event.message}</p>}
    <a className="action-link" href={runLink(run)}>Open evaluation <ArrowRight size={15} /></a>
  </div>;
}

export function Dashboard({ api, firstName, email = "", profile, profileStatus, history = false, onValidate, onSettings = () => {}, onIdea = () => {} }: {
  api: Client; firstName: string; email?: string; profile?: Profile | null; profileStatus?: ReactNode;
  history?: boolean; onValidate: () => void; onSettings?: () => void; onIdea?: (id: string) => void;
}) {
  const [refresh, setRefresh] = useState(0);
  const refreshLists = useCallback(() => setRefresh((value) => value + 1), []);
  const ideas = useList(api.ideas, refresh);
  const runs = useList(api.recent, refresh);
  const ordered = [...(ideas.items ?? [])].sort((left, right) => Date.parse(newest(right)) - Date.parse(newest(left)));
  const title = (run: RunSummary) => ordered.find((item) => item.idea.id === run.idea_id)?.idea.title
    ?? (run.workflow === "discover" ? "Opportunity discovery" : `${workflowLabels[run.workflow]} evaluation`);
  const active = runs.items?.find((run) => run.workflow !== "challenge" && !terminal(run.status));

  if (history) return <section id="recent" tabIndex={-1} className="orbital-history">
    <header className="page-heading"><h1>History</h1><p>Open your saved ideas and recent evaluations.</p></header>
    <h2>Saved ideas</h2>
    <ListState {...ideas} pending={!ideas.items}><IdeasList ideas={ordered} onIdea={onIdea} /></ListState>
    <h2>Recent evaluations</h2>
    <ListState {...runs} pending={!runs.items}>{runs.items?.length ? <ul className="orbital-list">
      {runs.items.map((run) => <li key={run.run_id}><a href={runLink(run)} className="orbital-idea"><span>{title(run)}</span><Badge status={run.status} /></a></li>)}
    </ul> : <p className="muted">No evaluations yet.</p>}</ListState>
  </section>;

  return <div className="orbital-dashboard">
    <div className="orbital-waves" aria-hidden="true"><span /><span /></div>
    <header className="orbital-heading"><p>Dashboard</p><span>Your orbital workspace for startup ideas</span></header>
    <section className="orbital-hero" aria-label="Start an evaluation">
      <div className="orbital-visual">
        <Orbit />
        <div className="orbital-wordmark" aria-hidden="true"><Sparkles size={28} /><strong>Ide<span>Axis</span></strong><small>AI Startup Idea Analysis</small></div>
      </div>
      <h1>{firstName ? <>Welcome back, <span>{firstName}.</span></> : <>Welcome to <span>IdeAxis.</span></>}</h1>
      <p>Discover opportunities. Validate with evidence.</p>
      <div className="orbital-actions">
        <a href="#/discover" className="button orbital-primary"><Sparkles size={19} />Discover Ideas <ArrowRight size={17} /></a>
        <button type="button" className="button orbital-secondary" onClick={onValidate}><FlaskConical size={19} />Validate an Idea <ArrowRight size={17} /></button>
      </div>
    </section>
    <div className="orbital-columns">
      <section aria-labelledby="orbital-ideas"><h2 id="orbital-ideas"><Clock3 />Recent Ideas</h2>
        <ListState {...ideas} pending={!ideas.items}><IdeasList ideas={ordered.slice(0, 3)} onIdea={onIdea} /></ListState>
        <a href="#/history" className="action-link">View all in History <ArrowRight size={15} /></a>
      </section>
      <section aria-labelledby="orbital-runs"><h2 id="orbital-runs"><Activity />Ongoing Evaluations</h2>
        <ListState {...runs} pending={!runs.items}>{active
          ? <ActiveRun key={active.run_id} run={active} title={title(active)} onFinished={refreshLists} />
          : <p className="muted">No evaluations in progress.</p>}</ListState>
      </section>
      <section aria-labelledby="orbital-profile"><h2 id="orbital-profile"><UserRound />Profile Summary</h2>
        <div className="orbital-person"><span aria-hidden="true" className="avatar">{(firstName || email || "I")[0].toUpperCase()}</span>
          <div><strong>{firstName || "Your account"}</strong><small>{email}</small></div></div>
        {profile === undefined ? profileStatus : profile ? <dl className="orbital-profile">
          <div><dt>Objective</dt><dd>{goalLabels[profile.goal]}</dd></div>
          <div><dt>Availability</dt><dd>{profile.hours_per_week} hours per week</dd></div>
          {profile.skills.length > 0 && <div><dt>Skills</dt><dd>{profile.skills.slice(0, 4).join(", ")}</dd></div>}
        </dl> : <p className="muted">Add preferences to tailor your evaluations.</p>}
        <button type="button" className="text-button" onClick={onSettings}>Edit profile <ArrowRight size={15} /></button>
      </section>
    </div>
  </div>;
}
