import { useEffect, useRef, useState } from "react";
import { Activity, AlertCircle, Check, Circle, GitFork, Layers3, Radio, ShieldCheck } from "lucide-react";
import { ApiError, errorMessage, terminal, type BudgetApproval, type Client, type Run } from "./api";
import type { ProgressEvent, RunBudget, TraceStep, Usage } from "./analysis-contracts";

const scorers = [
  ["demand_pain", "Demand & pain"], ["competition_differentiation", "Competition & differentiation"],
  ["feasibility", "Feasibility & learning"], ["risk", "Risk"],
] as const;
type Phase = "pending" | "running" | "completed" | "approval" | "failed" | "skipped" | "cancelled" | "unreported";
const phaseLabels: Record<Phase, string> = {
  pending: "Pending", running: "Running", completed: "Completed", approval: "Awaiting approval",
  failed: "Failed", skipped: "Skipped", cancelled: "Cancelled", unreported: "No event reported",
};
type Node = { key: string; label: string; x: number; y: number; phase: Phase; detail?: string };
const terminalEvent = (event: ProgressEvent) => event.kind === "result" && terminal(event.status);

function useActivity(api: Client, runId: string, finished: boolean) {
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [traces, setTraces] = useState<TraceStep[]>([]);
  const [usage, setUsage] = useState<Usage>();
  const [budget, setBudget] = useState<RunBudget | null>();
  const [connection, setConnection] = useState("Connecting to progress events");
  const [telemetryError, setTelemetryError] = useState("");
  const last = useRef(0);
  const complete = useRef(false);
  const after = useRef(0);

  useEffect(() => {
    if (complete.current) return;
    if (typeof EventSource === "undefined") { setConnection("Live events are unavailable in this browser"); return; }
    let source: EventSource;
    let retry: ReturnType<typeof setTimeout>;
    let retries = 0;
    let ended = false;
    function connect() {
      source = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events?after=${last.current}`);
      source.onopen = () => setConnection("Connected to progress events");
      source.addEventListener("progress", (message: MessageEvent<string>) => {
        let event: ProgressEvent;
        try { event = JSON.parse(message.data) as ProgressEvent; } catch { return; }
        if (!Number.isInteger(event.sequence) || event.sequence <= last.current) return;
        last.current = event.sequence;
        retries = 0;
        setEvents((values) => [...values.slice(-239), event]);
        if (terminalEvent(event)) {
          ended = true;
          complete.current = true;
          source.close();
          setConnection("Run events complete");
        }
      });
      source.onerror = () => {
        source.close();
        if (ended) return;
        if (finished) { setConnection("Run ended. Some progress events may be unavailable."); return; }
        setConnection("Progress connection lost. Reconnecting…");
        retry = setTimeout(connect, Math.min(1500 * 2 ** Math.min(retries++, 4), 20000));
      };
    }
    connect();
    return () => { ended = true; source.close(); clearTimeout(retry); };
  }, [finished, runId]);

  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function collect() {
      const captured = after.current;
      try {
        const { trace, usage: metrics, budget: reservation } = await api.telemetry(runId, captured, abort.signal);
        if (abort.signal.aborted) return;
        if (trace.items.length) {
          after.current = Math.max(captured, ...trace.items.map((step) => step.step_id));
          setTraces((current) => [...current, ...trace.items].slice(-400));
        }
        setUsage(metrics);
        setBudget(reservation);
        setTelemetryError("");
        if (!finished || trace.next_after != null) timer = setTimeout(() => void collect(), 7500);
      } catch (cause) {
        if (abort.signal.aborted) return;
        setTelemetryError(errorMessage(cause));
        if (!finished) timer = setTimeout(() => void collect(), cause instanceof ApiError && cause.status === 429 ? 60000 : 12000);
      }
    }
    void collect();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [api, finished, runId]);
  return { events, traces, usage, budget, connection, telemetryError };
}

function belongs(key: string, value: string | null | undefined, operation?: string | null) {
  if (key === "evidence") return value === "evidence" || value === "m6_citations";
  if (key === "critic") return value === "critic" && (!operation || operation === "review_claims");
  if (key === "verdict_engine") return value === key && (!operation || ["compute_verdict", "apply_reviewed_objections"].includes(operation));
  return value === key;
}

function isStart(event: ProgressEvent) {
  return /started\.|^Retrieving evidence|^Requesting the verdict|^Checking claims/.test(event.message ?? "");
}

export function graphState(run: Run, events: ProgressEvent[], traces: TraceStep[], approval?: BudgetApproval | null): Node[] {
  const finished = terminal(run.status);
  const critic = run.workflow === "challenge" || traces.some((step) => step.agent === "critic")
    || events.some((event) => event.tool === "critic");
  const clarification = events.some((event) => event.kind === "question" || event.status === "waiting_for_answer");
  const reusedInputs = run.workflow === "validate" && events.some((event) => event.tool === "cache" && event.message?.startsWith("Cache hit:"));
  const scoring = run.workflow === "challenge" ? scorers.filter(([key]) =>
    events.some((event) => event.agent === key) || traces.some((step) => step.agent === key),
  ) : scorers;
  const nodes = [
    ...(run.workflow === "discover" ? [["m7_analysis", "Niche & trends"], ["m8_debate", "Ideator · Gap Analyst · Skeptic"]] : []),
    ...(clarification ? [["clarification", "Clarification"]] : []),
    ...(run.workflow !== "challenge" ? [["evidence", "Evidence retrieval"]] : []),
    ...scoring,
    ...(critic ? [["critic", "Critic"]] : []),
    ["verdict_engine", "Verdict Engine"],
  ];
  return nodes.map(([key, label], index) => {
    const angle = 2 * Math.PI * index / nodes.length - Math.PI / 2;
    const trace = [...traces].reverse().find((step) => belongs(key, step.agent, step.operation)
      && step.outcome && step.operation !== "downstream_attempt");
    const start = [...events].reverse().find((event) => belongs(key, event.agent ?? event.tool) && isStart(event));
    let phase: Phase = finished ? "unreported" : "pending";
    if (trace) phase = trace.outcome === "succeeded" ? "completed" : trace.outcome === "cancelled" ? "cancelled" : "failed";
    else if (reusedInputs && (key === "evidence" || scorers.some(([id]) => key === id))) phase = "skipped";
    if (start && (!trace?.finished_at || Date.parse(start.ts) > Date.parse(trace.finished_at)) && !finished) phase = "running";
    if ((key === "clarification" && run.status === "waiting_for_answer")
        || (run.status === "waiting_for_approval"
          && ((approval?.plan.operation === "evidence_retrieval" && key === "evidence")
            || (approval?.plan.operation === "model_scoring" && scorers.some(([id]) => key === id))
            || (!approval && run.workflow === "discover" && key === "m7_analysis")))) phase = "approval";
    return { key, label, phase, detail: phase === "failed" ? trace?.error_category ?? undefined : undefined,
      x: 50 + 39 * Math.cos(angle), y: 50 + 36 * Math.sin(angle) };
  });
}

export function LiveNetwork({ api, run, approval }: { api: Client; run: Run; approval?: BudgetApproval | null }) {
  const activity = useActivity(api, run.run_id, terminal(run.status));
  const { events, traces, usage, budget, connection, telemetryError } = activity;
  const nodes = graphState(run, events, traces, approval);
  const review = nodes.some((node) => node.key === "critic");
  const clarification = nodes.some((node) => node.key === "clarification");
  const selective = run.workflow === "challenge" && nodes.some((node) => scorers.some(([key]) => key === node.key));
  const stages = run.workflow === "discover" ? ["Setup", "Niche analysis", "Evidence", "Debate", "Candidate scoring", ...(review ? ["Review"] : []), "Verdict"]
    : run.workflow === "challenge" ? ["Verify claim", "Review", ...(selective ? ["Selective scoring"] : []), "Decision"]
    : ["Setup", ...(clarification ? ["Clarification"] : []), "Evidence", "Parallel scoring", ...(review ? ["Review"] : []), "Verdict"];
  const measuredTokens = usage && (usage.tokens_in.total != null || usage.tokens_out.total != null)
    ? (usage.tokens_in.total ?? 0) + (usage.tokens_out.total ?? 0) : null;
  const partialTokens = usage && [usage.tokens_in, usage.tokens_out].some((reading) => reading.total == null || reading.unmeasured || reading.partial);
  const cost = usage?.cost_usd;

  return <div className="live-layout">
    <div className="live-main">
      <div className="live-stages" aria-label="Execution sequence">
        {stages.join(" → ")}
      </div>
      <div className="agent-network" aria-hidden="true">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none">
          <ellipse className="agent-orbit" cx="50" cy="50" rx="44" ry="41" />
          <ellipse className="agent-orbit outer" cx="50" cy="50" rx="48" ry="47" />
          {nodes.map((node) => <line key={node.key} className={`agent-connection ${node.phase}`} x1="50" y1="50" x2={node.x} y2={node.y} pathLength="100" />)}
        </svg>
        <div className={`agent-node agent-hub ${run.status === "running" ? "running" : run.status === "succeeded" ? "completed" : run.status === "failed" ? "failed" : "pending"}`}><Layers3 /><strong>Orchestrator</strong></div>
        {nodes.map((node) => <div key={node.key} className={`agent-node ${node.phase}`} style={{ left: `${node.x}%`, top: `${node.y}%` }}>
          {node.phase === "completed" ? <Check /> : node.phase === "failed" ? <AlertCircle /> : node.phase === "running" ? <Activity /> : <Circle />}
          <strong>{node.label}</strong>
        </div>)}
      </div>
      <ul className="agent-state-list" aria-label="Agent states">{nodes.map((node) => <li key={node.key}><span>{node.label}</span>
        <strong className={node.phase}>{phaseLabels[node.phase]}{node.detail ? ` · ${node.detail}` : ""}</strong></li>)}</ul>
    </div>
    <aside className="live-activity">
      <h2><Radio size={20} />Live Activity</h2>
      <p className="muted" role="status">{connection}</p>
      <div className="live-meters">
        <div><span>Tokens reported</span><strong>{measuredTokens?.toLocaleString() ?? "Unavailable"}</strong>{measuredTokens != null && partialTokens && <small>Partial</small>}</div>
        <div><span>Spend reported</span><strong>{cost?.total != null ? `$${cost.total.toFixed(4)}` : "Unavailable"}</strong>{cost?.total != null && (cost.partial > 0 || cost.unmeasured > 0) && <small>Partial</small>}</div>
      </div>
      {telemetryError && <p className="muted">Some telemetry is unavailable. {telemetryError}</p>}
      {events.length ? <ol className="live-feed" aria-label="Recent progress events">{events.slice(-6).reverse().map((event) => <li key={event.sequence}>
        <strong>{event.agent ?? event.tool ?? "Workflow"}</strong>
        <span>{event.message ?? event.kind}</span>
      </li>)}</ol> : <p className="muted">No progress events received yet.</p>}
      <details className="analysis-disclosure"><summary><ShieldCheck size={17} />Budget reservations</summary>
        {budget ? <dl className="live-budget">{Object.entries(budget.limits).filter(([, limit]) => limit > 0).map(([unit, limit]) =>
          <div key={unit}><dt>{unit.replaceAll("_", " ")}</dt><dd>{budget.reserved[unit as keyof typeof budget.reserved]} / {limit}</dd></div>)}</dl>
          : <p className="muted">This run has no reported reservation ledger.</p>}</details>
      <details className="analysis-disclosure"><summary><GitFork size={17} />Trace details</summary>
        {traces.length ? <ul className="live-feed">{traces.slice(-16).reverse().map((step) => <li key={step.step_id}>
          <strong>{step.operation ?? step.kind}</strong><span>{[step.agent, step.outcome, step.error_category,
            step.retries ? `${step.retries} retries` : "", step.fallback_count ? `${step.fallback_count} fallbacks` : ""].filter(Boolean).join(" · ")}</span>
        </li>)}</ul> : <p className="muted">No trace steps are available.</p>}</details>
    </aside>
  </div>;
}
