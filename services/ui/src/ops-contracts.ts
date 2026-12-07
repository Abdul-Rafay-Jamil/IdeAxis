import type { RunSummary } from "./api";
import type { Measurement, TraceStep, Usage } from "./analysis-contracts";

export interface OperationalMetrics {
  runs: Partial<Record<RunSummary["status"], number>>;
  cache_hit_rate: number | null;
  cache_hits: number;
  cache_misses: number;
  cache_invalid: number;
  fallbacks: Measurement;
  blocked_injections?: Measurement;
  approval_decisions?: { approved: number; declined: number };
  agent_latency_ms?: Record<string, Measurement>;
  cost_per_verdict_usd?: number | null;
  costed_verdicts?: number;
  completed_validate?: number;
  duration_ms: Measurement;
  usage: Usage;
}

export interface TracePage {
  items: (TraceStep & { parent_step: number | null; module: string | null; latency_ms: number; fallback_used: boolean | null })[];
  next_after: number | null;
}

export interface ReplayAvailability {
  state: "ready" | "incomplete" | "unsupported" | "expired";
  expires_at: string | null;
}

type Observation = { value: number | null; samples: number };
export interface DriftReport {
  state: string;
  measured_at: string;
  trigger: string;
  error: string | null;
  baseline_kind: string | null;
  identity: { cohort: string; backend: string };
  findings: Record<string, { state: string; current: Observation | null; baseline: Observation | null; delta: number | null }>;
}
type Suite = { state: string; passed: number | null; failed: number | null };
export interface EvaluationSummary {
  measured_at: string;
  mode: string;
  state: string;
  behavior: Suite;
  retrieval: Suite;
  replay: Suite;
  drift: Suite;
  verdict_reference?: { state: string; tuning_inputs: number; holdout_inputs: number;
    baseline_holdout_accuracy: number | null; selected_holdout_accuracy: number | null } | null;
  retrieval_reference?: { recall_at_5: number; mrr: number; ndcg_at_5: number } | null;
}
export interface OperatorReports {
  evaluation: EvaluationSummary | null;
  ingestion_status: DriftReport | null;
  retrieval: DriftReport | null;
  corpus: DriftReport | null;
  workflow: DriftReport | null;
  model: DriftReport | null;
}
