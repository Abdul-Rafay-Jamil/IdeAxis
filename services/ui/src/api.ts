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
}
export interface Run {
  run_id: string;
  workflow: Workflow;
  status: Status;
  error: string | null;
  verdict: { verdict: Decision; reason?: string } | null;
  ranked_ideas: Array<{ idea_id: string; title: string; verdict: { verdict: Decision } }> | null;
  discovery?: { outcome: "ranked" | "insufficient_evidence" | "all_defeated" | "no_ideas" } | null;
}
export type Accepted = { run_id: string; status: Status };
export interface Session { token: string; email: string; expiresAt: number }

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
  not_found: "This item is unavailable for your account.",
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

type Options = { method?: "GET" | "POST" | "PUT"; data?: unknown; signal?: AbortSignal; key?: string };

function requestFactory(token?: string, onExpired?: () => void) {
  return async function request<T>(path: string, options: Options = {}): Promise<T> {
    const headers = new Headers({ Accept: "application/json" });
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (options.data !== undefined) headers.set("Content-Type", "application/json");
    if (options.key) headers.set("Idempotency-Key", options.key);
    const response = await fetch(`/api${path}`, {
      method: options.method ?? "GET", headers,
      body: options.data === undefined ? undefined : JSON.stringify(options.data),
      signal: options.signal, cache: "no-store", redirect: "error", credentials: "omit",
    });
    if (!response.ok) {
      if (response.status === 401) onExpired?.();
      const body = await response.json().catch(() => null);
      const code: unknown = body?.error?.code;
      throw new ApiError(response.status, typeof code === "string" ? code : "request_failed");
    }
    return await response.json() as T;
  };
}

export async function signIn(email: string, password: string, register: boolean): Promise<Session> {
  if (!window.isSecureContext) throw new ApiError(0, "insecure_origin");
  const request = requestFactory();
  const data = { email, password };
  if (register) await request("/auth/register", { method: "POST", data });
  const result = await request<{ access_token: string; expires_in: number }>("/auth/login", { method: "POST", data });
  return { email, token: result.access_token, expiresAt: Date.now() + result.expires_in * 1000 };
}

export function client(session: Session, onExpired: () => void) {
  const request = requestFactory(session.token, onExpired);
  return {
    profile: (signal?: AbortSignal) => request<Profile>("/profile", { signal }),
    saveProfile: (data: Preferences) => request<Profile>("/profile", { method: "PUT", data }),
    recent: (signal?: AbortSignal) => request<{ items: RunSummary[] }>("/runs?limit=5", { signal }),
    ideas: (signal?: AbortSignal) => request<{ items: Array<{ idea: { id: string; title: string } }> }>("/ideas", { signal }),
    run: (id: string, signal?: AbortSignal) => request<Run>(`/runs/${encodeURIComponent(id)}`, { signal }),
    discover: (data: { max_ideas: number; niche?: string }, key: string) => request<Accepted>("/discover", { method: "POST", data, key }),
    validate: (idea_text: string, key: string) => request<Accepted>("/validate", { method: "POST", data: { idea_text }, key }),
    approve: (id: string, approve: boolean) => request<Accepted>(`/runs/${encodeURIComponent(id)}/approve`, { method: "POST", data: { approve } }),
  };
}
export type Client = ReturnType<typeof client>;

export const identifier = /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/;
export function parseRoute(hash: string): { page: "dashboard" | "discover"; runId?: string } {
  const parts = hash.replace(/^#\/?/, "").split("/");
  const page = parts[0] === "discover" ? "discover" : "dashboard";
  return parts.length === 3 && parts[1] === "run" && identifier.test(parts[2])
    ? { page, runId: parts[2] } : { page };
}

export function tags(text: string): string[] {
  return [...new Set(text.split(",").map((tag) => tag.trim()).filter(Boolean))];
}

export function preferences(profile: Profile): Preferences {
  const { interests, skills, goal, hours_per_week, weeks_available, team_size, compute } = profile;
  return { interests, skills, goal, hours_per_week, weeks_available, team_size, compute };
}
