import { useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, Hourglass, Radar, XCircle } from "lucide-react";
import { ApiError, decisionLabel, errorMessage, terminal, workflowLabels, type Client, type Run } from "./api";
import { Alert, Badge, Busy, IconTile } from "./components";

const outcomes = {
  ranked: "Your opportunities are ready.",
  insufficient_evidence: "There was too little reliable evidence for these preferences. Try broader interests or remove the niche filter.",
  no_ideas: "No ideas matched this search. Try different interests.",
  all_defeated: "No ideas survived the debate. Try broadening your search.",
};

export function RunPanel({ api, runId, back }: { api: Client; runId: string; back: string }) {
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    let next: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const current = await api.run(runId, abort.signal);
        if (abort.signal.aborted) return;
        setRun(current);
        setError("");
        if (!terminal(current.status) && !current.status.startsWith("waiting_")) {
          next = setTimeout(() => void poll(), 2500);
        }
      } catch (cause) {
        if (!abort.signal.aborted) setError(errorMessage(cause));
      }
    }
    void poll();
    return () => { clearTimeout(next); abort.abort(); };
  }, [api, runId, reload]);

  async function approve(value: boolean) {
    setBusy(true);
    setActionError("");
    try { await api.approve(runId, value); setReload((version) => version + 1); }
    catch (cause) { setActionError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  const title = run ? `${workflowLabels[run.workflow]} run` : "Evaluation progress";

  return <>
    <a href={back} className="back-link"><ArrowLeft size={16} />{back === "#/discover" ? "Back to Discover" : "Back to Dashboard"}</a>
    <header className="page-heading"><h1>{title}</h1><p>Track the status of your evaluation.</p></header>
    <section className="card run-panel" aria-labelledby="status-title">
      <div className="form-intro">
        <IconTile icon={run?.status === "succeeded" ? CheckCircle2 : run?.status === "failed" ? XCircle : Radar} tone="violet" />
        <div><h2 id="status-title">Run status</h2>{run && <Badge status={run.status} />}</div>
      </div>
      {error && <><Alert>{error}</Alert><button className="button secondary" onClick={() => { setError(""); setReload((version) => version + 1); }}>Refresh status</button></>}
      {!run && !error && <p role="status"><Busy>Loading run…</Busy></p>}
      {actionError && <><Alert>{actionError}</Alert><button className="text-button" onClick={() => { setActionError(""); setReload((version) => version + 1); }}>Refresh status</button></>}
      {run && <div aria-live="polite" className="run-message">
        {(run.status === "running" || run.status === "queued") && <p><Busy>{run.status === "queued" ? "Waiting for an available worker…" : "Your evaluation is in progress…"}</Busy></p>}
        {run.status === "waiting_for_approval" && run.workflow === "discover" && <>
          <p><Hourglass size={17} aria-hidden="true" /> Approve this larger search to continue.</p>
          <div className="inline-actions">
            <button className="button primary" disabled={busy} onClick={() => void approve(true)}>Approve and continue</button>
            <button className="button secondary" disabled={busy} onClick={() => void approve(false)}>Decline</button>
          </div>
        </>}
        {run.status === "waiting_for_approval" && run.workflow !== "discover" && <p>This evaluation is paused for a budget approval. Manage it through the gateway’s approval API.</p>}
        {run.status === "waiting_for_answer" && <p>This evaluation requires more information before it can continue.</p>}
        {run.status === "failed" && <Alert>{run.error ? new ApiError(503, run.error).message : "The evaluation could not finish."}</Alert>}
        {run.status === "cancelled" && <p>The evaluation was cancelled.</p>}
        {run.status === "succeeded" && <>
          {run.discovery && <p>{outcomes[run.discovery.outcome]}</p>}
          {run.verdict && <p><strong>{decisionLabel(run.verdict.verdict)}</strong>{run.verdict.reason ? ` — ${run.verdict.reason}` : ""}</p>}
          {run.ranked_ideas && run.ranked_ideas.length > 0 && <ol className="result-list">
            {run.ranked_ideas.map((idea) => <li key={idea.idea_id}><span>{idea.title}</span><strong>{decisionLabel(idea.verdict.verdict)}</strong></li>)}
          </ol>}
        </>}
      </div>}
    </section>
  </>;
}
