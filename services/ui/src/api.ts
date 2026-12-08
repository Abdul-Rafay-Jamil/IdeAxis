import type { BudgetUnits, ChallengeInput, ChallengeResult, EvaluationDetail, RunBudget, TraceStep, Usage, Verdict, WhatIfResult } from "./analysis-contracts";
import type { OperationalMetrics, OperatorReports, ReplayAvailability, TracePage } from "./ops-contracts";

export type Goal = "startup" | "portfolio" | "course_project";
export type Compute = "laptop" | "free_gpu" | "paid";
export type Status =
  | "queued" | "running" | "waiting_for_approval" | "waiting_for_answer"
  | "succeeded" | "failed" | "cancelled";
export type Workflow = "discover" | "validate" | "challenge";
export type Decision = "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";

export interface Preferences {
  interests: string[];
  skills: string[];
  goal: Goal;
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: Compute;
}
export type Profile = Preferences & { user_id: string; version: number };
export interface RunSummary {
  run_id: string;
  idea_id: string | null;
  workflow: Workflow;
  status: Status;
  created_at: string;
  updated_at?: string;
  idea_version?: number | null;
  elapsed_ms?: number | null;
}
export interface IdeaSummary {
  idea: { id: string; title: string };
  latest_decision?: Decision | null;
  created_at: string;
  updated_at?: string | null;
}
export interface IdeaDetails {
  idea: IdeaSummary["idea"];
  versions: Array<{
    version: { version: number; text: string; created_at: string };
    run_id: string | null;
    verdict: Verdict | null;
  }>;
}
export interface Run {
  run_id: string;
  workflow: Workflow;
  status: Status;
  error: string | null;
  idea_id?: string | null;
  profile_version?: number;
  evidence_mode?: "mock" | "live";
  notice?: string | null;
  clarification_question?: string | null;
  challenge?: ChallengeResult | null;
  verdict: Verdict | null;
  ranked_ideas: Array<{ idea_id: string; title: string; reason: string; debate_idea_id: string | null; verdict: Verdict }> | null;
  discovery?: {
    outcome: "ranked" | "insufficient_evidence" | "all_defeated" | "no_ideas";
    analysis?: { niches: Array<{ niche_id: string; name: string }> };
    debate?: { survivors: { idea: { idea_id: string; pitch: string } }[] } | null;
  } | null;
}
export type Accepted = { run_id: string; status: Status };
export type ValidateInput = { title: string; idea_text: string; idea_id?: string; base_version?: number };
export interface BudgetApproval {
  id: string;
  status: "pending" | "approved" | "declined" | "expired" | "consumed" | "invalidated";
  expires_at: string;
  plan: {
    operation: "evidence_retrieval" | "model_scoring";
    estimate: BudgetUnits;
    current: BudgetUnits;
    increase: BudgetUnits;
  };
}
export interface Session { email: string; expiresAt: number }
export type Draft = Pick<Preferences, "skills" | "interests">;
export interface OnboardingState { profile_complete: boolean; draft: Draft | null }

export const goalLabels: Record<Goal, string> = {
  startup: "Startup", portfolio: "Portfolio", course_project: "Course project",
};
export const computeLabels: Record<Compute, string> = {
  laptop: "Laptop", free_gpu: "Free cloud GPU", paid: "Paid compute",
};
export const workflowLabels: Record<Workflow, string> = {
  discover: "Discover", validate: "Validate", challenge: "Challenge",
};
export const statusLabels: Record<Status, string> = {
  queued: "Queued", running: "In progress", waiting_for_approval: "Approval needed",
  waiting_for_answer: "Answer requested", succeeded: "Complete", failed: "Failed", cancelled: "Cancelled",
};
export const decisionLabel = (decision: Decision) => ({
  GO: "Go", PIVOT: "Pivot", "NO-GO": "No-go", INSUFFICIENT_EVIDENCE: "Insufficient evidence",
})[decision];

export const terminal = (status: Status) => ["succeeded", "failed", "cancelled"].includes(status);

const errors: Record<string, string> = {
  invalid_credentials: "The email or password is incorrect.",
  email_taken: "An account already exists for this email.",
  duplicate_email: "An account already exists for this email.",
  invalid_request: "Check the values you entered and try again.",
  validation_error: "Check the values you entered and try again.",
  profile_required: "Save your preferences before starting an evaluation.",
  unknown_niche: "That niche ID wasn’t recognized. Try Discover without a niche filter.",
  rate_limited: "Too many requests. Wait a moment and try again.",
  approval_not_pending: "This approval has already been handled. Refresh the run status.",
  approval_conflict: "This approval changed or expired. Refresh the run status.",
  approval_declined: "The requested action was declined, so this evaluation stopped.",
  approval_expired: "The request expired before it was approved.",
  not_found: "This item is unavailable for your account.",
  idea_version_conflict: "This idea has changed. Open its latest version before applying improvements.",
  insecure_origin: "Use HTTPS or localhost to sign in.",
  unauthenticated: "Your session has expired. Sign in again to continue.",
};

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(errors[code] ?? (status === 422 ? errors.invalid_request
      : status >= 500 ? "The service is temporarily unavailable. Please try again."
      : "The request could not be completed. Please try again."));
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Unable to reach IdeAxis. Check your connection and try again.";
}

type Options = { method?: "GET" | "POST" | "PUT" | "DELETE"; data?: unknown; signal?: AbortSignal; key?: string };

function requestFactory(onExpired?: () => void) {
  return async function request<T>(path: string, options: Options = {}): Promise<T> {
    const headers = new Headers({ Accept: "application/json" });
    if (options.method && options.method !== "GET") headers.set("X-IdeAxis-Client", "browser");
    if (options.data !== undefined) headers.set("Content-Type", "application/json");
    if (options.key) headers.set("Idempotency-Key", options.key);
    const response = await fetch(`/api${path}`, {
      method: options.method ?? "GET", headers,
      body: options.data === undefined ? undefined : JSON.stringify(options.data),
      signal: options.signal, cache: "no-store", redirect: "error", credentials: "same-origin",
    });
    if (!response.ok) {
      if (response.status === 401 && !options.signal?.aborted) onExpired?.();
      const body = await response.json().catch(() => null);
      const code: unknown = body?.error?.code;
      throw new ApiError(response.status, typeof code === "string" ? code : "request_failed");
    }
    return (response.status === 204 ? undefined : await response.json()) as T;
  };
}

type SessionResponse = { email: string; expires_in: number };
function readSession(result: SessionResponse): Session {
  return { email: result.email, expiresAt: Date.now() + result.expires_in * 1000 };
}

export async function restoreSession(signal: AbortSignal): Promise<Session | null> {
  const result = await requestFactory()<SessionResponse | null>("/auth/session", { signal });
  return result ? readSession(result) : null;
}

export async function signIn(email: string, password: string, register: boolean): Promise<Session> {
  if (!window.isSecureContext) throw new ApiError(0, "insecure_origin");
  const request = requestFactory();
  const data = { email, password };
  const path = register ? "/auth/session/register" : "/auth/session";
  return readSession(await request<SessionResponse>(path, { method: "POST", data }));
}

export function signOut(): Promise<void> {
  return requestFactory()<void>("/auth/session", { method: "DELETE" });
}

export function onboarding(signal: AbortSignal): Promise<OnboardingState> {
  return requestFactory()<OnboardingState>("/onboarding", { signal });
}

export function saveDraft(data: Draft): Promise<Draft> {
  return requestFactory()<Draft>("/onboarding", { method: "PUT", data });
}

export function client(onExpired: () => void) {
  const request = requestFactory(onExpired);
  return {
    profile: (signal?: AbortSignal) => request<Profile>("/profile", { signal }),
    saveProfile: (data: Preferences) => request<Profile>("/profile", { method: "PUT", data }),
    recent: (signal?: AbortSignal) => request<{ items: RunSummary[] }>("/runs?limit=50", { signal }),
    runPage: (offset: number, limit: number, signal?: AbortSignal) =>
      request<{ items: RunSummary[]; next_offset: number | null }>(`/runs?limit=${limit}&offset=${offset}`, { signal }),
    metrics: (signal?: AbortSignal) => request<OperationalMetrics>("/metrics?limit=20", { signal }),
    runMetrics: (id: string, signal?: AbortSignal) =>
      request<{ run: RunSummary; metrics: OperationalMetrics }>(`/runs/${encodeURIComponent(id)}/metrics`, { signal }),
    trace: (id: string, after: number, signal?: AbortSignal) =>
      request<TracePage>(`/runs/${encodeURIComponent(id)}/trace?after=${after}`, { signal }),
    replay: (id: string, signal?: AbortSignal) =>
      request<ReplayAvailability>(`/runs/${encodeURIComponent(id)}/replay`, { signal }),
    operatorReports: (signal?: AbortSignal) => request<OperatorReports>("/agenticops/reports", { signal }),
    ideas: (signal?: AbortSignal) => request<{ items: IdeaSummary[] }>("/ideas", { signal }),
    idea: (id: string, signal?: AbortSignal) => request<IdeaDetails>(`/ideas/${encodeURIComponent(id)}/versions`, { signal }),
    run: (id: string, signal?: AbortSignal) => request<Run>(`/runs/${encodeURIComponent(id)}`, { signal }),
    telemetry: (id: string, after: number, signal?: AbortSignal) =>
      request<{ trace: { items: TraceStep[]; next_after: number | null }; usage: Usage; budget: RunBudget | null }>(`/runs/${encodeURIComponent(id)}/telemetry?after=${after}`, { signal }),
    evaluation: (runId: string, ideaId: string, signal?: AbortSignal) => request<EvaluationDetail>(`/runs/${encodeURIComponent(runId)}/evaluations/${encodeURIComponent(ideaId)}`, { signal }),
    whatIf: (runId: string, ideaId: string, signal?: AbortSignal) => request<WhatIfResult>(`/runs/${encodeURIComponent(runId)}/evaluations/${encodeURIComponent(ideaId)}/what-if`, { signal }),
    challenge: (ideaId: string, data: ChallengeInput, key: string) => request<Accepted>(`/ideas/${encodeURIComponent(ideaId)}/challenge`, { method: "POST", data, key }),
    discover: (data: { max_ideas: number; niche?: string }, key: string) => request<Accepted>("/discover", { method: "POST", data, key }),
    validate: (data: ValidateInput, key: string) => request<Accepted>("/validate", { method: "POST", data, key }),
    answerClarification: (id: string, answer: string) => request<void>(`/runs/${encodeURIComponent(id)}/clarification`, { method: "POST", data: { answer } }),
    approve: (id: string, approve: boolean) => request<Accepted>(`/runs/${encodeURIComponent(id)}/approve`, { method: "POST", data: { approve } }),
    approval: (id: string, signal?: AbortSignal) => request<{ approval: BudgetApproval | null }>(`/runs/${encodeURIComponent(id)}/approval`, { signal }),
    decideApproval: (id: string, approvalId: string, decision: "approve" | "decline") =>
      request<BudgetApproval>(`/runs/${encodeURIComponent(id)}/approval/${encodeURIComponent(approvalId)}`, { method: "POST", data: { decision } }),
  };
}
export type Client = ReturnType<typeof client>;

export const identifier = /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/;
export function parseRoute(hash: string): { page: "dashboard" | "discover" | "validate"; runId?: string; result?: true; ideaId?: string } {
  const parts = hash.replace(/^#\/?/, "").split("/");
  const page = parts[0] === "discover" || parts[0] === "validate" ? parts[0] : "dashboard";
  if (parts[1] !== "run" || !identifier.test(parts[2] ?? "")) return { page };
  if (parts.length === 3) return { page, runId: parts[2] };
  if (parts[3] === "result" && (parts.length === 4 || (parts.length === 5 && identifier.test(parts[4])))) {
    return { page, runId: parts[2], result: true, ...(parts[4] ? { ideaId: parts[4] } : {}) };
  }
  return { page };
}

export function tags(text: string): string[] {
  return [...new Set(text.split(",").map((tag) => tag.trim()).filter(Boolean))];
}

export function preferences(profile: Profile): Preferences {
  const { interests, skills, goal, hours_per_week, weeks_available, team_size, compute } = profile;
  return { interests, skills, goal, hours_per_week, weeks_available, team_size, compute };
}
