import { useCallback, useState } from "react";
import { ApiError, statusLabels, workflowLabels, type Client, type RunSummary } from "./api";
import type { Measurement } from "./analysis-contracts";
import type { DriftReport, OperationalMetrics } from "./ops-contracts";
import { ShortDate } from "./dashboard";
import { humanize, percent, RecordState, runHref, useRecord } from "./records";

function measured(metric: Measurement, format: (value: number) => string = (value) => value.toLocaleString()) {
  if (metric.total == null) return "Unavailable";
  return `${format(metric.total)}${metric.partial || metric.unmeasured ? " (partial coverage)" : ""}`;
}

function Metrics({ metrics, label, costLabel }: { metrics: OperationalMetrics; label: string; costLabel: string }) {
  return <section aria-label={label}>
    <h2>{label}</h2>
    <dl className="ops-metrics">
      <div><dt>Observed input tokens</dt><dd>{measured(metrics.usage.tokens_in)}</dd></div>
      <div><dt>Observed output tokens</dt><dd>{measured(metrics.usage.tokens_out)}</dd></div>
      <div><dt>{costLabel}</dt><dd>{measured(metrics.usage.cost_usd, (value) => `$${value.toFixed(6)}`)}</dd></div>
      <div><dt>Scoring cache hit rate</dt><dd>{percent(metrics.cache_hit_rate)}</dd>
        <small>{metrics.cache_hits} hit{metrics.cache_hits === 1 ? "" : "s"} · {metrics.cache_misses} {metrics.cache_misses === 1 ? "miss" : "misses"} · {metrics.cache_invalid} invalid</small></div>
      <div><dt>Reported model fallbacks</dt><dd>{measured(metrics.fallbacks)}</dd></div>
      <div><dt>Scorer evidence exclusions for suspected injection</dt><dd>{metrics.blocked_injections ? measured(metrics.blocked_injections) : "Unavailable"}</dd></div>
      {metrics.approval_decisions && <div><dt>Recorded approvals and declines</dt>
        <dd>{metrics.approval_decisions.approved} approved ? {metrics.approval_decisions.declined} declined</dd></div>}
      {metrics.completed_validate !== undefined && <div><dt>Mean measured scorer cost per Validate verdict</dt>
        <dd>{metrics.cost_per_verdict_usd == null ? "Unavailable" : '$' + metrics.cost_per_verdict_usd.toFixed(6)}</dd>
        <small>{metrics.costed_verdicts ?? 0} of {metrics.completed_validate} verdicts measured</small></div>}
      {Object.entries(metrics.agent_latency_ms ?? {}).map(([agent, latency]) => <div key={agent}>
        <dt>{humanize(agent)} mean latency</dt>
        <dd>{latency.total == null || !latency.measured ? "Unavailable" : Math.round(latency.total / latency.measured) + " ms"}</dd>
        <small>{latency.measured} recorded operations</small></div>)}
    </dl>
  </section>;
}

function LatestMetrics({ api }: { api: Client }) {
  const record = useRecord(api.metrics);
  return !record.value || record.error ? <RecordState {...record} label="Loading operational metrics…" />
    : <Metrics metrics={record.value} label="Latest 20 owned runs" costLabel="Observed run cost (USD)" />;
}

function TraceList({ api, id, after = 0 }: { api: Client; id: string; after?: number }) {
  const load = useCallback((signal: AbortSignal) => api.trace(id, after, signal), [api, id, after]);
  const record = useRecord(load);
  const [more, setMore] = useState(false);
  if (!record.value || record.error) return <RecordState {...record} label="Loading run traces…" />;
  const { items, next_after: next } = record.value;
  return <>
    {items.length ? <div className="records-scroll" tabIndex={0} role="region" aria-label="Run trace steps">
      <table className="records-table">
        <thead><tr><th scope="col">Step</th><th scope="col">Agent or module</th><th scope="col">Operation</th><th scope="col">Outcome</th><th scope="col">Latency</th></tr></thead>
        <tbody>{items.map((step) => <tr key={step.step_id}>
          <th scope="row">{step.step_id}{step.parent_step != null && <small> · parent {step.parent_step}</small>}</th>
          <td>{step.agent ?? step.module ?? "Unavailable"}</td><td>{humanize(step.operation ?? step.kind)}</td>
          <td>{humanize(step.outcome ?? "unavailable")}{step.error_category && <small> · {humanize(step.error_category)}</small>}
            {step.fallback_used && <small> · fallback</small>}</td>
          <td>{step.latency_ms.toLocaleString()} ms</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="muted">No traces are available for this run.</p>}
    {next != null && (more ? <TraceList api={api} id={id} after={next} /> : <button className="button secondary" onClick={() => setMore(true)}>Load more trace steps</button>)}
  </>;
}

function RunOperations({ api, run }: { api: Client; run: RunSummary }) {
  const id = run.run_id;
  const [showTrace, setShowTrace] = useState(false);
  const loadMetrics = useCallback((signal: AbortSignal) => api.runMetrics(id, signal), [api, id]);
  const loadReplay = useCallback((signal: AbortSignal) => api.replay(id, signal), [api, id]);
  const loadApproval = useCallback((signal: AbortSignal) => api.approval(id, signal), [api, id]);
  const metrics = useRecord(loadMetrics);
  const replay = useRecord(loadReplay);
  const approval = useRecord(loadApproval);
  return <section className="stack">
    <div className="records-actions">
      <strong>{workflowLabels[run.workflow]} · {statusLabels[run.status]}</strong>
      <a className="action-link" href={runHref(id, run.workflow)}>Open evaluation</a>
    </div>
    <p className="muted">Elapsed time: {run.elapsed_ms == null ? "Unavailable" : `${run.elapsed_ms.toLocaleString()} ms`}</p>
    {!metrics.value || metrics.error ? <RecordState {...metrics} label="Loading run metrics…" />
      : <Metrics metrics={metrics.value.metrics} label="Selected run" costLabel={run.workflow === "validate" && run.status === "succeeded" ? "Observed cost per verdict (USD)" : "Observed run cost (USD)"} />}
    <dl className="ops-metrics">
      <div><dt>Budget approval</dt><dd>{!approval.value || approval.error ? <RecordState {...approval} label="Loading approval…" />
        : approval.value.approval ? humanize(approval.value.approval.status) : "No recorded budget approval"}</dd></div>
      <div><dt>Protected replay</dt><dd>{!replay.value || replay.error ? <RecordState {...replay} label="Loading replay status…" />
        : <>{replay.value.state === "ready" ? "Ready for offline operator replay" : humanize(replay.value.state)}
          {replay.value.expires_at && <> · expires <ShortDate value={replay.value.expires_at} /></>}</>}</dd></div>
    </dl>
    <details className="records-details" onToggle={(event) => { if (event.currentTarget.open) setShowTrace(true); }}>
      <summary>Run trace and agent latency</summary>
      {showTrace && <TraceList api={api} id={id} />}
    </details>
  </section>;
}

function Drift({ report, label }: { report: DriftReport | null; label: string }) {
  return <details className="records-details">
    <summary>{label} · {report ? humanize(report.state) : "Unavailable"}</summary>
    {report && <>
      <p><time dateTime={report.measured_at}>{new Date(report.measured_at).toLocaleString()}</time> · {humanize(report.identity.cohort)}
        {" · "}{report.identity.backend} · {report.trigger} · Baseline: {report.baseline_kind ? humanize(report.baseline_kind) : "Unavailable"}</p>
      {report.error && <p role="status">{humanize(report.error)}</p>}
      {Object.entries(report.findings).map(([metric, finding]) => <p key={metric}>
        <strong>{humanize(metric)}</strong> · {humanize(finding.state)}
        {" · Current: "}{finding.current?.value ?? "Unavailable"}{finding.current && ` (n=${finding.current.samples})`}
        {" · Baseline: "}{finding.baseline?.value ?? "Unavailable"}{finding.baseline && ` (n=${finding.baseline.samples})`}
      </p>)}
    </>}
  </details>;
}

function Reports({ api }: { api: Client }) {
  const load = useCallback((signal: AbortSignal) => api.operatorReports(signal).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 403) return null;
    throw error;
  }), [api]);
  const record = useRecord(load);
  const reports = record.value;
  return <section aria-label="Operator reports" className="stack">
    <h2>Evaluation and drift reports</h2>
    {reports === undefined || record.error ? <RecordState {...record} label="Checking report access…" />
      : reports === null ? <p className="muted">Operator access is required to view these reports.</p>
        : <>
          <details className="records-details" open><summary>Evaluation · {reports.evaluation?.state ?? "Unavailable"}</summary>
            {reports.evaluation && <><p>{reports.evaluation.mode} · <ShortDate value={reports.evaluation.measured_at} /></p>
              {reports.evaluation.verdict_reference && <p>
                Golden reference ? {reports.evaluation.verdict_reference.state} ? {reports.evaluation.verdict_reference.tuning_inputs}/12 tuning and {reports.evaluation.verdict_reference.holdout_inputs}/12 holdout inputs.
                {reports.evaluation.verdict_reference.baseline_holdout_accuracy != null && <>
                  {" "}Holdout agreement {percent(reports.evaluation.verdict_reference.baseline_holdout_accuracy)} to {percent(reports.evaluation.verdict_reference.selected_holdout_accuracy)}.
                </>}
              </p>}
              {reports.evaluation.retrieval_reference && <p>
                Development retrieval reference ? Recall@5 {percent(reports.evaluation.retrieval_reference.recall_at_5)} ? MRR {percent(reports.evaluation.retrieval_reference.mrr)} ? nDCG@5 {percent(reports.evaluation.retrieval_reference.ndcg_at_5)}
              </p>}
              <ul>{(["behavior", "retrieval", "replay", "drift"] as const).map((suite) => {
                const result = reports.evaluation?.[suite];
                return <li key={suite}>{suite}{suite === "behavior" && " (synthetic)"} · {result?.state} · {result?.passed ?? "—"} passed · {result?.failed ?? "—"} failed</li>;
              })}</ul></>}
          </details>
          <Drift label="Latest ingestion status" report={reports.ingestion_status} />
          <Drift label="Retrieval drift" report={reports.retrieval} />
          <Drift label="Corpus drift" report={reports.corpus} />
          <Drift label="Workflow drift" report={reports.workflow} />
          <Drift label="Model drift" report={reports.model} />
        </>}
  </section>;
}

export function AgenticOps({ api }: { api: Client }) {
  const runs = useRecord(api.recent);
  const [selected, setSelected] = useState("");
  const run = runs.value?.items.find((item) => item.run_id === selected);
  return <section className="records-page">
    <header className="page-heading"><h1>AgenticOps</h1><p>Inspect recorded run usage, agent traces and operational reports.</p></header>
    <LatestMetrics api={api} />
    <p className="muted">Hosted-only fallback counts and blocked prompt-injection counts are unavailable.</p>
    <section className="stack" aria-label="Run inspection">
      <h2>Inspect a run</h2>
      {!runs.value || runs.error ? <RecordState {...runs} label="Loading recent runs…" />
        : runs.value.items.length ? <label>Recent evaluation<select value={selected} onChange={(event) => setSelected(event.target.value)}>
          <option value="">Choose an evaluation</option>
          {runs.value.items.map((item) => <option key={item.run_id} value={item.run_id}>
            {workflowLabels[item.workflow]} · {statusLabels[item.status]} · {new Date(item.created_at).toLocaleString()} · {item.run_id.slice(-8)}
          </option>)}
        </select></label> : <p className="muted">No runs have been recorded for this account.</p>}
      {run && <RunOperations key={run.run_id} api={api} run={run} />}
    </section>
    <Reports api={api} />
  </section>;
}
