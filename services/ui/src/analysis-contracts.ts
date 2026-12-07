import type { Decision, Status } from "./api";

export const dimensions = {
  demand_pain: "Demand and pain", competition: "Competition", differentiation: "Differentiation",
  feasibility: "Feasibility", risk: "Risk", learning: "Learning and portfolio value",
} as const;
export type Dimension = keyof typeof dimensions;
export interface Evidence {
  evidence_id: string; quote: string; source: string; url: string; retrieved_at: string;
  source_title?: string | null;
}
export interface Score {
  dimension: Dimension; score: number; confidence: number; reason: string; evidence_ids: string[];
}
export interface Verdict {
  idea_id: string; run_id: string; version: number; verdict: Decision; reason: string;
  score: number | null; confidence: number | null; stability: string | null;
  gates: Record<string, "pass" | "fail" | "not_evaluated">;
  weights: Record<Dimension, number>; scores: Score[]; weakest_dimension: Dimension | null;
  versions: { engine: string; rubrics: string; profile_weights: string };
}
export interface Finding {
  dimension: Dimension; disposition: string; reason: string; evidence_ids: string[];
}
interface Review { findings: Finding[]; evidence: Evidence[] }
export interface ChallengeInput {
  base_run_id: string; version: number; dimension: Dimension;
  kind: "recheck" | "counterevidence"; evidence_ids?: string[]; excerpt?: string;
}
export interface ChallengeResult {
  request: ChallengeInput; disposition: "accepted" | "rejected"; review: Review;
  rerun_dimensions: Dimension[]; verdict: Verdict | null;
}
export interface EvaluationDetail {
  idea: { id: string; title: string }; version: { version: number; text: string; created_at: string };
  verdict: Verdict; evidence: Evidence[]; reviews: Review[]; challenge_available: boolean;
  withdrawn_evidence?: Evidence[];
}
export interface WhatIfResult {
  current: Verdict; projected: Verdict | null; explanation: string;
  blockers: { code: string; explanation: string }[];
  changes: { dimension: Dimension; original_score: number; proposed_score: number; explanation: string }[];
}
export interface ProgressEvent {
  sequence: number; status: Status; kind: string; ts: string;
  agent?: string | null; tool?: string | null; message?: string | null;
  estimated_cost_usd?: number | null; cost_usd?: number | null;
}
export interface TraceStep {
  step_id: number; agent: string | null; operation: string | null; outcome: string | null;
  finished_at: string | null; retries: number; fallback_count: number | null;
  error_category: string | null; kind: string;
}
export interface Measurement { total: number | null; measured?: number; unmeasured: number; partial: number }
export interface Usage { tokens_in: Measurement; tokens_out: Measurement; cost_usd: Measurement }
export type BudgetUnits = Record<"steps" | "calls" | "pages" | "input_tokens" | "completion_tokens" | "model_calls" | "cost_microusd", number>;
export interface RunBudget { limits: BudgetUnits; reserved: BudgetUnits }
