import { useEffect, useState } from "react";
import { ArrowRight, Clock3, Compass, FileCheck2, FlaskConical, Layers3 } from "lucide-react";
import { errorMessage, workflowLabels, type Client, type RunSummary } from "./api";
import { Alert, Badge, Busy, ExternalArrow, IconTile } from "./components";

const date = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" });

export function Dashboard({ api, firstName, onValidate }: { api: Client; firstName: string; onValidate: () => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const abort = new AbortController();
    api.recent(abort.signal).then((result) => {
      if (!abort.signal.aborted) setRuns(result.items);
    }).catch((cause: unknown) => {
      if (!abort.signal.aborted) setError(errorMessage(cause));
    });
    api.ideas(abort.signal).then((result) => {
      if (!abort.signal.aborted) setTitles(Object.fromEntries(result.items.map(({ idea }) => [idea.id, idea.title])));
    }).catch(() => { /* Run history is still useful when idea titles are unavailable. */ });
    return () => abort.abort();
  }, [api, attempt]);

  return (
    <>
      <header className="page-heading">
        <h1>{firstName ? `Welcome back, ${firstName}.` : "Your dashboard"}</h1>
        <p>Find your next idea or put an existing one to the test.</p>
      </header>
      <section className="action-grid" aria-label="Start an evaluation">
        <a className="card action-card discover-action" href="#/discover">
          <IconTile icon={Compass} tone="violet" /><ExternalArrow />
          <h2>Discover ideas</h2>
          <p>Find evidence-backed opportunities that fit your interests and resources.</p>
          <span className="action-link">Start discovering <ArrowRight size={15} /></span>
        </a>
        <button className="card action-card" type="button" onClick={onValidate}>
          <IconTile icon={FlaskConical} tone="blue" /><ExternalArrow />
          <h2>Validate an idea</h2>
          <p>Test an idea against real evidence to see how it holds up.</p>
          <span className="action-link secondary-link">Start validating <ArrowRight size={15} /></span>
        </button>
      </section>
      <section className="recent" aria-labelledby="recent-title" id="recent" tabIndex={-1}>
        <div className="section-heading">
          <div><h2 id="recent-title">Recent evaluations</h2><p>Pick up where you left off.</p></div>
          <span className="section-icon" aria-hidden="true"><Clock3 size={18} /></span>
        </div>
        <div className="card recent-card">
          {error ? <div className="padded"><Alert>{error}</Alert><button className="button secondary" onClick={() => { setError(""); setAttempt(attempt + 1); }}>Try again</button></div>
            : runs === null ? <div className="padded muted" role="status"><Busy>Loading evaluations…</Busy></div>
            : runs.length === 0 ? (
              <div className="empty">
                <IconTile icon={Layers3} />
                <h3>No evaluations yet</h3>
                <p>Discover opportunities or validate an idea to start building your history.</p>
                <a href="#/discover" className="action-link">Discover your first idea <ArrowRight size={15} /></a>
              </div>
            ) : (
              <ul className="run-list">
                {runs.map((run) => {
                  const type = workflowLabels[run.workflow];
                  const title = run.idea_id ? titles[run.idea_id] || `${type} evaluation` : "Opportunity discovery";
                  return <li key={run.run_id}>
                    <a href={`#/${run.workflow === "discover" ? "discover" : "dashboard"}/run/${run.run_id}`} className="run-link">
                      <span className="row-icon"><FileCheck2 size={17} aria-hidden="true" /></span>
                      <span className="run-copy"><strong>{title}</strong><span>{type} <span aria-hidden="true">·</span> {date.format(new Date(run.created_at))}</span></span>
                      <Badge status={run.status} /><ArrowRight className="row-arrow" size={16} aria-hidden="true" />
                    </a>
                  </li>;
                })}
              </ul>
            )}
        </div>
      </section>
    </>
  );
}
