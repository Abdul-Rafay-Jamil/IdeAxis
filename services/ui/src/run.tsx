import { useEffect, useRef, useState } from "react";
import { Activity, ArrowLeft, ArrowRight, Hourglass } from "lucide-react";
import { ApiError, errorMessage, terminal, workflowLabels, type BudgetApproval, type Client, type Run } from "./api";
import { Alert, Badge, Busy } from "./components";
import { EvaluationBackground } from "./evaluation-design";
import { LiveNetwork } from "./live-network";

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
  const [answer, setAnswer] = useState("");
  const [approval, setApproval] = useState<BudgetApproval | null>();
  const deciding = useRef(false);
  const budgetPause = run?.status === "waiting_for_approval" && run.workflow !== "discover";
  useEffect(() => {
    const abort = new AbortController();
    let next: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const current = await api.run(runId, abort.signal);
        if (abort.signal.aborted) return;
        setRun(current);
        setError("");
        if (!terminal(current.status)) {
          next = setTimeout(() => void poll(), current.status.startsWith("waiting_") ? 8000 : 2500);
        }
      } catch (cause) {
        if (!abort.signal.aborted) setError(errorMessage(cause));
      }
    }
    void poll();
    return () => { clearTimeout(next); abort.abort(); };
  }, [api, runId, reload]);

  useEffect(() => {
    if (!budgetPause) return;
    const abort = new AbortController();
    api.approval(runId, abort.signal).then(({ approval: plan }) => {
      if (!abort.signal.aborted) setApproval(plan);
    }).catch((cause: unknown) => {
      if (!abort.signal.aborted) setActionError(errorMessage(cause));
    });
    return () => abort.abort();
  }, [api, budgetPause, reload, runId]);

  async function approve(value: boolean) {
    if (deciding.current) return;
    deciding.current = true;
    setBusy(true);
    setActionError("");
    try {
      if (budgetPause && approval?.status === "pending") {
        setApproval(await api.decideApproval(runId, approval.id, value ? "approve" : "decline"));
      } else if (run?.workflow === "discover") {
        const updated = await api.approve(runId, value);
        setRun({ ...run, status: updated.status });
      }
      setReload((version) => version + 1);
    }
    catch (cause) { setActionError(errorMessage(cause)); }
    finally { deciding.current = false; setBusy(false); }
  }
  async function clarify() {
    if (deciding.current || answer.trim().length < 10) return;
    deciding.current = true;
    setBusy(true);
    setActionError("");
    try {
      await api.answerClarification(runId, answer.trim());
      setAnswer("");
      setReload((version) => version + 1);
    } catch (cause) { setActionError(errorMessage(cause)); }
    finally { deciding.current = false; setBusy(false); }
  }

  const result = `${back}/run/${runId}/result`;

  return <div className="evaluation-page analysis-page">
    <EvaluationBackground />
    <a href={back} className="back-link"><ArrowLeft size={16} />{back === "#/discover" ? "Back to Discover" : back === "#/validate" ? "Back to Validate" : "Back to Dashboard"}</a>
    <header className="analysis-heading"><Activity aria-hidden="true" /><h1>Live Analysis</h1>{run && <Badge status={run.status} />}</header>
    {run && <p className="analysis-meta">{workflowLabels[run.workflow]} evaluation{run.profile_version ? ` · Profile version ${run.profile_version}` : ""}</p>}
    <section className="run-panel analysis-controls" aria-label="Run status">
      {error && <><Alert>{error}</Alert><button className="button secondary" onClick={() => { setError(""); setReload((version) => version + 1); }}>Refresh status</button></>}
      {!run && !error && <p role="status"><Busy>Loading run…</Busy></p>}
      {actionError && <><Alert>{actionError}</Alert><button className="text-button" onClick={() => { setActionError(""); setReload((version) => version + 1); }}>Refresh status</button></>}
      {run && <div className="run-message">
        {(run.status === "running" || run.status === "queued") && <p><Busy>{run.status === "queued" ? "Waiting for an available worker…" : "Your evaluation is in progress…"}</Busy></p>}
        {run.status === "waiting_for_approval" && run.workflow === "discover" && <>
          <p><Hourglass size={17} aria-hidden="true" /> Approve this larger search to continue.</p>
          <div className="inline-actions">
            <button className="button primary" disabled={busy} onClick={() => void approve(true)}>Approve and continue</button>
            <button className="button secondary" disabled={busy} onClick={() => void approve(false)}>Decline</button>
          </div>
        </>}
        {budgetPause && (approval?.status === "pending" ? <>
          <p><Hourglass size={17} aria-hidden="true" />Approve {approval.plan.operation === "evidence_retrieval" ? "evidence retrieval" : "model scoring"} to continue.</p>
          <dl className="approval-summary">
            <div><dt>Estimated requests</dt><dd>{approval.plan.estimate.calls}</dd></div>
            {approval.plan.estimate.pages > 0 && <div><dt>Estimated pages</dt><dd>{approval.plan.estimate.pages}</dd></div>}
            {approval.plan.increase.pages > 0 && <div><dt>Additional pages requested</dt><dd>{approval.plan.increase.pages}</dd></div>}
            {approval.plan.current.pages > 0 && <div><dt>Current page limit</dt><dd>{approval.plan.current.pages}</dd></div>}
            {approval.plan.estimate.model_calls > 0 && <div><dt>Estimated model calls</dt><dd>{approval.plan.estimate.model_calls}</dd></div>}
            {approval.plan.estimate.cost_microusd != null && <div><dt>Estimated cost</dt><dd>${(approval.plan.estimate.cost_microusd / 1_000_000).toFixed(4)}</dd></div>}
            <div><dt>Expires</dt><dd><time dateTime={approval.expires_at}>{new Date(approval.expires_at).toLocaleString()}</time></dd></div>
          </dl>
          <div className="inline-actions">
            <button className="button primary" disabled={busy} onClick={() => void approve(true)}>Approve and continue</button>
            <button className="button secondary" disabled={busy} onClick={() => void approve(false)}>Decline</button>
          </div>
        </> : actionError ? null : approval === undefined ? <Busy>Loading approval…</Busy> : <p>No pending approval is available. Refresh to check for changes.</p>)}
        {run.status === "waiting_for_answer" && (run.clarification_question
          ? <form onSubmit={(event) => { event.preventDefault(); void clarify(); }}>
              <label htmlFor="clarification-answer">{run.clarification_question}</label>
              <textarea id="clarification-answer" value={answer} minLength={10} maxLength={512}
                required disabled={busy} onChange={(event) => setAnswer(event.target.value)} />
              <button className="button primary" disabled={busy || answer.trim().length < 10}>Answer and continue</button>
            </form>
          : <p>Clarification is unavailable for this run. Start a new evaluation with more context.</p>)}
        {run.status === "failed" && <Alert>{run.error ? new ApiError(503, run.error).message : "The evaluation could not finish."}</Alert>}
        {run.status === "cancelled" && <p>The evaluation was cancelled.</p>}
        {run.status === "succeeded" && <>
          {run.discovery && <p>{outcomes[run.discovery.outcome]}</p>}
          <a className="button evaluation-primary" href={result}>Open results <ArrowRight size={17} /></a>
          {!!run.discovery?.analysis?.niches.length && <details className="validate-context">
            <summary>Niche IDs from this run</summary>
            <ul>{run.discovery.analysis.niches.map((niche) => <li key={niche.niche_id}>{niche.name} · <code>{niche.niche_id}</code></li>)}</ul>
          </details>}
        </>}
      </div>}
    </section>
    {run && <LiveNetwork key={runId} api={api} run={run} approval={approval} />}
  </div>;
}
