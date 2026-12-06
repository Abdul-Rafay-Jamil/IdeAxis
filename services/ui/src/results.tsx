import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, BookOpen, ChevronRight, MessageCircle, ShieldCheck, SlidersHorizontal, Sparkles } from "lucide-react";
import { decisionLabel, errorMessage, type Client, type Run } from "./api";
import { dimensions, type EvaluationDetail, type Evidence, type Score, type Verdict } from "./analysis-contracts";
import { Alert, Busy, Dialog } from "./components";
import { EvaluationBackground } from "./evaluation-design";
import { Challenge, Improve, WhatIf } from "./verdict-actions";

const decisions = { GO: "go", PIVOT: "pivot", "NO-GO": "no-go", INSUFFICIENT_EVIDENCE: "insufficient" } as const;
const printScore = (score: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(score);
const runResult = (run: string, idea: string) => `#/dashboard/run/${run}/result/${idea}`;

function useResult<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [value, setValue] = useState<T>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    load(abort.signal).then((data) => { if (!abort.signal.aborted) { setValue(data); setError(""); } })
      .catch((cause: unknown) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [retry, load]);
  return { value, error, retry: () => { setError(""); setRetry((previous) => previous + 1); } };
}

function LoadingResult({ error, retry }: { error: string; retry: () => void }) {
  return error ? <><Alert>{error}</Alert><button className="button secondary" onClick={retry}>Try again</button></>
    : <div role="status"><Busy>Loading evaluation…</Busy></div>;
}

export function EvidenceLink({ item }: { item: Evidence }) {
  let url: URL | undefined;
  try {
    const parsed = new URL(item.url);
    if (["https:", "http:"].includes(parsed.protocol)) url = parsed;
  } catch { /* Source metadata can be missing on older records. */ }
  return url ? <a className="action-link" href={url.href} target="_blank" rel="noopener noreferrer">{url.hostname} <ArrowRight size={14} /></a> : <span>{item.source}</span>;
}

function EvidenceSources({ detail, run }: { detail: EvaluationDetail; run: Run }) {
  const sources = new Map(detail.evidence.map((item) => [item.evidence_id, item]));
  for (const review of detail.reviews) for (const item of review.evidence) sources.set(item.evidence_id, item);
  const withdrawn = new Set(detail.withdrawn_evidence?.map((item) => item.evidence_id));
  for (const item of detail.withdrawn_evidence ?? []) sources.set(item.evidence_id, item);
  const contradictory = run.challenge?.disposition === "accepted" && run.challenge.request.kind === "counterevidence"
    ? run.challenge.request.evidence_ids ?? [] : [];
  return sources.size ? <ul className="analysis-detail-list evidence-list">{[...sources.values()].map((item) => {
    const claims = detail.verdict.scores.filter((score) => score.evidence_ids.includes(item.evidence_id));
    const findings = detail.reviews.flatMap((review) => review.findings.filter((finding) => finding.evidence_ids.includes(item.evidence_id)));
    return <li key={item.evidence_id} id={`citation-${item.evidence_id}`}>
      <strong>{item.source_title ?? item.source}</strong> <span className="muted">· {item.source} · </span><code>{item.evidence_id}</code>
      {withdrawn.has(item.evidence_id) && <p>Withdrawn from this evaluation</p>}
      {contradictory.includes(item.evidence_id) && <p>Accepted counterevidence</p>}
      <blockquote>{item.quote}</blockquote><EvidenceLink item={item} />
      {claims.length > 0 && <p className="muted">Cited for {claims.map((score) => dimensions[score.dimension]).join(", ")}</p>}
      {findings.map((finding, index) => <p key={index}>{finding.disposition}: {finding.reason}</p>)}
    </li>;
  })}</ul> : <p className="muted">This evaluation has no stored source excerpts.</p>;
}

function DimensionRow({ name, score, weight, evidence }: { name: string; score?: Score; weight?: number; evidence: Evidence[] }) {
  return <details className="verdict-dimension">
    <summary><span>{name}</span><span className="dimension-track" aria-hidden="true"><span style={{ width: `${(score?.score ?? 0) * 20}%` }} /></span>
      <strong>{score ? `${printScore(score.score)} / 5` : "Unavailable"}</strong></summary>
    <div className="dimension-detail">
      <p>Weight {weight != null ? `${weight}%` : "unavailable"} · Confidence {score?.confidence ?? "unavailable"}</p>
      {score && <><p>{score.reason}</p>{score.evidence_ids.length > 0 && <ul>{score.evidence_ids.map((id) => {
        const item = evidence.find((entry) => entry.evidence_id === id);
        return <li key={id}><code>{id}</code>{item && <> · <EvidenceLink item={item} /></>}</li>;
      })}</ul>}</>}
    </div>
  </details>;
}

function VersionLinks({ api, detail }: { api: Client; detail: EvaluationDetail }) {
  const load = useCallback((signal: AbortSignal) => api.idea(detail.idea.id, signal), [api, detail.idea.id]);
  const { value, error, retry } = useResult(load);
  if (!value) return <LoadingResult error={error} retry={retry} />;
  return <ul className="analysis-detail-list">{[...value.versions].reverse().map((item) => <li key={item.version.version}>
    {item.run_id && item.verdict ? <a className="action-link" href={runResult(item.run_id, detail.idea.id)}>
      Version {item.version.version} · {decisionLabel(item.verdict.verdict)} <ArrowRight size={15} /></a>
      : <>Version {item.version.version} · Verdict unavailable</>}
  </li>)}</ul>;
}

export function VerdictCard({ verdict, evidence }: { verdict: Verdict; evidence: Evidence[] }) {
  const gates = Object.entries(verdict.gates);
  const allPassed = gates.length > 0 && gates.every(([, value]) => value === "pass");
  const failure = gates.some(([, value]) => value === "fail");
  const score = verdict.verdict === "INSUFFICIENT_EVIDENCE" ? null : verdict.score;
  return <>
    <div className="verdict-overview">
      <div className={`verdict-gauge ${decisions[verdict.verdict]}`}>
        <div className="verdict-ring">
          <svg viewBox="0 0 200 200" aria-hidden="true">
            <circle className="ring-track" cx="100" cy="100" r="89" />
            {score != null && <circle className="ring-value" cx="100" cy="100" r="89" pathLength="100"
              style={{ strokeDasharray: `${score} 100` }} />}
          </svg>
          <div className="ring-label">{score != null && <><strong>{printScore(score)}</strong><small>out of 100</small></>}
            <span>{decisionLabel(verdict.verdict)}</span></div>
        </div>
        <p>{verdict.confidence != null ? `Confidence ${verdict.confidence}` : "Confidence unavailable"}{verdict.stability && ` · ${verdict.stability}`}</p>
      </div>
      <div className="verdict-dimensions" aria-label="Scoring dimensions">{Object.entries(dimensions).map(([id, name]) => <DimensionRow key={id}
        name={name} score={verdict.scores.find((entry) => entry.dimension === id)}
        weight={verdict.weights[id as keyof typeof verdict.weights]} evidence={evidence} />)}</div>
    </div>
    <details className={`verdict-gates ${allPassed ? "passed" : failure ? "blocked" : ""}`}>
      <summary><ShieldCheck size={23} />{allPassed ? "All hard gates passed" : failure ? "One or more hard gates failed" : "Hard gate results"}</summary>
      <ul>{gates.map(([gate, value]) => <li key={gate}>{gate}: {value.replaceAll("_", " ")}</li>)}</ul>
    </details>
    <p className="verdict-reason">{verdict.reason}</p>
  </>;
}

function RankList({ run, back }: { run: Run; back: string }) {
  const outcomes = { ranked: "Ranked by the evaluation workflow.", insufficient_evidence: "There was too little evidence to rank ideas.", all_defeated: "No ideas survived the debate.", no_ideas: "The workflow did not find matching ideas." };
  const descriptions = new Map(run.discovery?.debate?.survivors.map(({ idea }) => [idea.idea_id, idea.pitch]));
  return <>
    <h1>Discovery results</h1>
    <p className="muted">{run.discovery ? outcomes[run.discovery.outcome] : "No discovery outcome was recorded."}</p>
    <ol className="ranked-results">{run.ranked_ideas?.map((idea) => <li key={idea.idea_id}>
      <div><h2>{idea.title}</h2>{idea.debate_idea_id && descriptions.get(idea.debate_idea_id) && <p>{descriptions.get(idea.debate_idea_id)}</p>}
        <p>{idea.reason}</p><a className="action-link" href={`${back}/result/${idea.idea_id}`}>Open verdict <ArrowRight size={16} /></a></div>
      <div className={`ranked-decision ${decisions[idea.verdict.verdict]}`}><strong>{decisionLabel(idea.verdict.verdict)}</strong>
        {idea.verdict.score != null && <span>{printScore(idea.verdict.score)} / 100</span>}</div>
    </li>)}</ol>
  </>;
}

function ChallengeSummary({ run }: { run: Run }) {
  const result = run.challenge;
  if (!result) return null;
  const ideaId = result.verdict?.idea_id ?? run.idea_id;
  return <section className="challenge-summary" aria-label="Critic decision">
    <h2>Claim challenge: {result.disposition}</h2>
    <p>{dimensions[result.request.dimension]} · {result.request.kind === "recheck" ? "Evidence recheck" : "Counterevidence"}</p>
    {result.review.findings.map((finding, index) => <p key={index}><strong>{finding.disposition}:</strong> {finding.reason}</p>)}
    {result.review.evidence.map((item) => <div key={item.evidence_id}><code>{item.evidence_id}</code> <EvidenceLink item={item} /></div>)}
    {result.rerun_dimensions.length > 0 && <p>Re-evaluated: {result.rerun_dimensions.map((dimension) => dimensions[dimension]).join(", ")}</p>}
    {ideaId && <a className="action-link" href={runResult(result.request.base_run_id, ideaId)}>Original verdict <ArrowRight size={15} /></a>}
  </section>;
}

function IdeaVerdict({ api, run, ideaId }: { api: Client; run: Run; ideaId: string }) {
  const load = useCallback((signal: AbortSignal) => api.evaluation(run.run_id, ideaId, signal), [api, run.run_id, ideaId]);
  const { value: detail, error, retry } = useResult(load);
  const [dialog, setDialog] = useState<"evidence" | "what-if" | "challenge" | "improve" | null>(null);
  const [versions, setVersions] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  if (!detail) return <LoadingResult error={error} retry={retry} />;
  const goRun = (id: string, page: "validate" | "dashboard") => { window.location.hash = `/${page}/run/${id}`; };
  return <>
    <header className="verdict-heading"><p>Idea evaluation · Version {detail.version.version}</p><h1>{detail.idea.title}</h1></header>
    <ChallengeSummary run={run} />
    <section className="verdict-surface" aria-label="Verdict and scores">
      <VerdictCard verdict={detail.verdict} evidence={detail.evidence} />
      <div className="verdict-actions">
        <button onClick={() => setDialog("evidence")}><BookOpen />Supporting evidence <ChevronRight size={16} /></button>
        <button onClick={() => setDialog("what-if")}><SlidersHorizontal />What-if analysis <ChevronRight size={16} /></button>
        {detail.challenge_available && detail.verdict.scores.some((score) => score.evidence_ids.length) &&
          <button onClick={() => setDialog("challenge")}><MessageCircle />Challenge a claim <ChevronRight size={16} /></button>}
      </div>
      <button className="button evaluation-primary improve-button" onClick={() => { setSuggestions([]); setDialog("improve"); }}><Sparkles size={19} />Create improved version</button>
      <details className="analysis-disclosure" onToggle={(event) => { if (event.currentTarget.open) setVersions(true); }}>
        <summary>Evaluation details and versions</summary>
        <p className="muted">Engine {detail.verdict.versions.engine} · Rubrics {detail.verdict.versions.rubrics}</p>
        {detail.verdict.weakest_dimension && <p>Weakest dimension: {dimensions[detail.verdict.weakest_dimension]}</p>}
        {run.notice && <p className="muted">{run.notice}</p>}
        {versions && <VersionLinks api={api} detail={detail} />}
      </details>
    </section>
    {dialog && <Dialog title={{ evidence: "Supporting evidence", "what-if": "What-if analysis", challenge: "Challenge a claim", improve: "Create improved version" }[dialog]} onClose={() => setDialog(null)}>
      {dialog === "evidence" ? <EvidenceSources detail={detail} run={run} />
        : dialog === "what-if" ? <WhatIf api={api} detail={detail} onImprove={(changes) => { setSuggestions(changes); setDialog("improve"); }} />
        : dialog === "challenge" ? <Challenge api={api} detail={detail} onRun={(id) => goRun(id, "dashboard")} />
        : <Improve api={api} detail={detail} suggestions={suggestions} onRun={(id) => goRun(id, "validate")} />}
    </Dialog>}
  </>;
}

export function Results({ api, runId, ideaId, back }: { api: Client; runId: string; ideaId?: string; back: string }) {
  const load = useCallback((signal: AbortSignal) => api.run(runId, signal), [api, runId]);
  const { value: run, error, retry } = useResult(load);
  const evaluatedIdea = ideaId ?? run?.verdict?.idea_id;
  return <div className="evaluation-page results-page">
    <EvaluationBackground />
    <a href={run?.workflow === "discover" && ideaId ? `${back}/result` : back} className="back-link"><ArrowLeft size={16} />
      {run?.workflow === "discover" && ideaId ? "Back to ranked ideas" : "Back to Live Analysis"}</a>
    {!run ? <LoadingResult error={error} retry={retry} />
      : run.status !== "succeeded" ? <><h1>Results are unavailable</h1><p>Open Live Analysis to see the current run status.</p></>
      : run.workflow === "discover" && !ideaId ? <RankList run={run} back={back} />
      : evaluatedIdea ? <IdeaVerdict key={evaluatedIdea} api={api} run={run} ideaId={evaluatedIdea} />
      : <><h1>Challenge result</h1><ChallengeSummary run={run} /></>}
  </div>;
}
