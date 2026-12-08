import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, client, parseRoute, tags, type Client, type Profile, type Run } from "../src/api";
import { AgenticOps } from "../src/agenticops";
import { CompareIdeas } from "../src/compare";
import { Dashboard } from "../src/dashboard";
import { Discover } from "../src/discover";
import { History } from "../src/history";
import { RunPanel } from "../src/run";
import { Validate } from "../src/validate";
import { graphState } from "../src/live-network";
import { VerdictCard } from "../src/results";
import type { Verdict } from "../src/analysis-contracts";

const profile: Profile = {
  user_id: "user-1", version: 1, skills: ["Python"], interests: ["Education"],
  goal: "portfolio", hours_per_week: 8, weeks_available: 10, team_size: 1, compute: "laptop",
};

const waiting: Run = {
  run_id: "run-1", workflow: "discover", status: "waiting_for_approval", error: null,
  verdict: null, ranked_ideas: null,
};
function api(): Client {
  return {
    profile: vi.fn().mockResolvedValue(profile),
    saveProfile: vi.fn().mockResolvedValue(profile),
    recent: vi.fn().mockResolvedValue({ items: [] }),
    runPage: vi.fn(), metrics: vi.fn(), runMetrics: vi.fn(),
    trace: vi.fn(), replay: vi.fn(), operatorReports: vi.fn(),
    ideas: vi.fn().mockResolvedValue({ items: [] }),
    idea: vi.fn(),
    run: vi.fn().mockResolvedValue(waiting),
    telemetry: vi.fn().mockRejectedValue(new ApiError(503, "upstream_unavailable")),
    evaluation: vi.fn(), whatIf: vi.fn(), challenge: vi.fn(),
    discover: vi.fn().mockResolvedValue({ run_id: waiting.run_id, status: waiting.status }),
    validate: vi.fn(), answerClarification: vi.fn(),
    approve: vi.fn().mockResolvedValue({ run_id: waiting.run_id, status: "queued" }),
    approval: vi.fn(),
    decideApproval: vi.fn(),
  };
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Dashboard and Discover", () => {
  it("uses run history and displays a real empty state", async () => {
    const service = api();
    render(<Dashboard api={service} firstName="Maya" onValidate={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Welcome back, Maya." })).toBeTruthy();
    expect(await screen.findByText("No evaluations in progress.")).toBeTruthy();
    expect(service.recent).toHaveBeenCalledOnce();
  });

  it("renders an actual active run, profile and up to three ideas ordered by update time", async () => {
    const service = api();
    const onIdea = vi.fn();
    vi.mocked(service.ideas).mockResolvedValue({
      items: ["a", "b", "c", "d"].map((id, index) => ({
        idea: { id, title: `Idea ${id}` },
        created_at: "2026-01-01T10:00:00Z", updated_at: `2026-01-0${index + 2}T10:00:00Z`,
        latest_decision: "GO",
      })),
    });
    vi.mocked(service.recent).mockResolvedValue({ items: [{
      run_id: "run-1", idea_id: null, workflow: "discover", status: "waiting_for_approval", created_at: "2026-01-01T10:00:00Z",
    }] });
    render(<Dashboard api={service} firstName="Maya" email="maya@example.test" profile={profile} onIdea={onIdea} onValidate={vi.fn()} />);
    expect(await screen.findByText("Approval needed")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open evaluation" }).getAttribute("href")).toBe("#/discover/run/run-1");
    expect(screen.getByText("8 hours per week")).toBeTruthy();
    expect(screen.queryByText("Idea a")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: /^Idea d/ }));
    expect(onIdea).toHaveBeenCalledWith("d");
  });

  it("keeps the dashboard usable when the ideas service fails and supports retry", async () => {
    const service = api();
    vi.mocked(service.ideas).mockRejectedValueOnce(new ApiError(503, "upstream_unavailable"));
    render(<Dashboard api={service} firstName="Maya" onValidate={vi.fn()} />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Discover Ideas" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/^No ideas yet/)).toBeTruthy();
  });

  it("reuses the saved profile and posts only supported Discover fields", async () => {
    const service = api();
    const onRun = vi.fn();
    render(<Discover api={service} profile={profile} onProfile={vi.fn()} onRun={onRun} onSettings={vi.fn()} />);
    expect(screen.getByDisplayValue("Education")).toBeTruthy();
    expect(screen.getByText("Specific niche").closest("details")?.open).toBe(false);
    fireEvent.change(screen.getByLabelText("Number of ideas"), { target: { value: "3" } });
    expect(screen.getByText("This run will require your approval.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Discover Ideas" }));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith("run-1"));
    expect(service.saveProfile).not.toHaveBeenCalled();
    expect(service.discover).toHaveBeenCalledWith({ max_ideas: 3 }, expect.any(String));
  });

  it("saves changed interests and objective before Discover and reuses the retry key", async () => {
    const service = api();
    vi.mocked(service.discover).mockRejectedValueOnce(new ApiError(503, "upstream_unavailable"));
    const saved = { ...profile, interests: ["Design", "Education", "Sustainability"], goal: "startup" as const };
    vi.mocked(service.saveProfile).mockResolvedValue(saved);
    const onProfile = vi.fn();
    render(<Discover api={service} profile={profile} onProfile={onProfile} onRun={vi.fn()} onSettings={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/^Areas of interest/), { target: { value: "Design, Education, Design" } });
    fireEvent.click(screen.getByRole("button", { name: "Sustainability" }));
    fireEvent.change(screen.getByLabelText("Evaluation goal"), { target: { value: "startup" } });
    fireEvent.change(screen.getByLabelText("Niche ID"), { target: { value: "education-study" } });
    fireEvent.click(screen.getByRole("button", { name: "Discover Ideas" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(onProfile).toHaveBeenCalledWith(saved);
    expect(service.saveProfile).toHaveBeenCalledWith({
      interests: saved.interests, skills: profile.skills, goal: saved.goal,
      hours_per_week: 8, weeks_available: 10, team_size: 1, compute: "laptop",
    });
    fireEvent.click(screen.getByRole("button", { name: "Discover Ideas" }));
    await waitFor(() => expect(service.discover).toHaveBeenCalledTimes(2));
    expect(vi.mocked(service.discover).mock.calls[0]).toEqual(vi.mocked(service.discover).mock.calls[1]);
    expect(service.discover).toHaveBeenCalledWith({ max_ideas: 2, niche: "education-study" }, expect.any(String));
  });

  it("shows approval and the insufficient-evidence outcome", async () => {
    const service = api();
    vi.mocked(service.run).mockResolvedValueOnce(waiting).mockResolvedValueOnce({
      ...waiting, status: "succeeded", discovery: { outcome: "insufficient_evidence" }, ranked_ideas: [],
    });
    render(<RunPanel api={service} runId="run-1" back="#/discover" />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve and continue" }));
    expect(service.approve).toHaveBeenCalledWith("run-1", true);
    expect(await screen.findByText(/^There was too little reliable evidence/)).toBeTruthy();
  });
});

it("clarifies a brief Validate submission, includes context in the idea text and blocks repeat submits", async () => {
  const service = api();
  const onRun = vi.fn();
  let accept!: (value: Awaited<ReturnType<Client["validate"]>>) => void;
  vi.mocked(service.validate).mockReturnValue(new Promise((resolve) => { accept = resolve; }));
  render(<Validate api={service} profile={profile} onRun={onRun} onSettings={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Idea title"), { target: { value: "Flashcard planner" } });
  fireEvent.change(screen.getByLabelText("Idea description"), { target: { value: "A flashcard planner." } });
  fireEvent.click(screen.getByRole("button", { name: "Validate an Idea" }));
  expect(service.validate).not.toHaveBeenCalled();
  expect(screen.getByText("Learning and portfolio value")).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.change(screen.getByLabelText(/^Who would use/), { target: { value: "Students" } });
  fireEvent.change(screen.getByLabelText(/^What problem/), { target: { value: "Spacing revision" } });
  const submit = screen.getByRole("button", { name: "Validate an Idea" });
  fireEvent.click(submit);
  fireEvent.submit(submit.closest("form")!);
  expect(service.validate).toHaveBeenCalledOnce();
  expect(service.validate).toHaveBeenCalledWith({
    title: "Flashcard planner", idea_text: "A flashcard planner.\n\nTarget audience: Students\n\nProblem: Spacing revision",
  }, expect.any(String));
  accept({ run_id: "validated", status: "queued" });
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("validated"));
});

it("uses the owner-scoped Validate budget endpoint to decline the actual approval", async () => {
  const service = api();
  const run: Run = { ...waiting, workflow: "validate" };
  const units = { pages: 0, calls: 0, model_calls: 0, cost_microusd: 0, steps: 0, input_tokens: 0, completion_tokens: 0 };
  const approval = {
    id: "budget-1", status: "pending", expires_at: "2026-12-06T12:00:00Z",
    plan: { operation: "evidence_retrieval", estimate: { ...units, pages: 10, calls: 2 }, current: { ...units, pages: 7 }, increase: { ...units, pages: 3 } },
  } as const;
  vi.mocked(service.run).mockResolvedValueOnce(run).mockResolvedValueOnce({ ...run, status: "cancelled" });
  vi.mocked(service.approval).mockResolvedValue({ approval });
  vi.mocked(service.decideApproval).mockResolvedValue({ ...approval, status: "declined" });
  render(<RunPanel api={service} runId="run-1" back="#/validate" />);
  fireEvent.click(await screen.findByRole("button", { name: "Decline" }));
  expect(service.decideApproval).toHaveBeenCalledWith("run-1", "budget-1", "decline");
  expect(service.approve).not.toHaveBeenCalled();
  expect(await screen.findByText("The evaluation was cancelled.")).toBeTruthy();
});

it("recovers from a Validate service failure with the same idempotency key", async () => {
  const service = api();
  const onRun = vi.fn();
  vi.mocked(service.validate).mockRejectedValueOnce(new ApiError(503, "upstream_unavailable"))
    .mockResolvedValueOnce({ run_id: "retry", status: "queued" });
  render(<Validate api={service} profile={profile} onRun={onRun} onSettings={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Idea title"), { target: { value: "Accessible revision planner" } });
  fireEvent.change(screen.getByLabelText("Idea description"), { target: {
    value: "A planner for university students who need to organize revision sessions around different course deadlines.",
  } });
  fireEvent.click(screen.getByRole("button", { name: "Validate an Idea" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Validate an Idea" }));
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("retry"));
  expect(vi.mocked(service.validate).mock.calls[0]).toEqual(vi.mocked(service.validate).mock.calls[1]);
});

it("uses a same-origin API and discards the session on unauthorized requests", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: "unauthenticated" } }), { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  const expire = vi.fn();
  const service = client(expire);
  await expect(service.profile()).rejects.toThrow("session has expired");
  const [url, options] = fetch.mock.calls[0];
  expect(url).toBe("/api/profile");
  expect(options.headers.has("Authorization")).toBe(false);
  expect(options.redirect).toBe("error");
  expect(options.credentials).toBe("same-origin");
  expect(expire).toHaveBeenCalledOnce();
});

it("keeps run navigation inside the workspace and normalizes tags", () => {
  expect(parseRoute("#/discover/run/run-42")).toEqual({ page: "discover", runId: "run-42" });
  expect(parseRoute("#/discover/run/..")).toEqual({ page: "discover" });
  expect(parseRoute("#/discover/run/run-42/result/idea-2")).toEqual({ page: "discover", runId: "run-42", result: true, ideaId: "idea-2" });
  expect(tags(" Education, , Python, Education ")).toEqual(["Education", "Python"]);
});

it("marks only observed running or completed operations and omits Discover roles on Validate", () => {
  const run = { ...waiting, workflow: "validate", status: "running" } as const;
  const nodes = graphState(run, [{ sequence: 1, status: "running", kind: "agent", agent: "demand_pain",
    ts: "2026-12-06T12:00:02Z", message: "Scoring started." }], [{ step_id: 2, agent: "evidence",
    operation: "retrieve_evidence", outcome: "succeeded", retries: 0, fallback_count: null,
    error_category: null, finished_at: "2026-12-06T12:00:01Z", kind: "tool_call" }]);
  expect(nodes.find((node) => node.key === "demand_pain")?.phase).toBe("running");
  expect(nodes.find((node) => node.key === "evidence")?.phase).toBe("completed");
  expect(nodes.find((node) => node.key === "risk")?.phase).toBe("pending");
  expect(nodes.some((node) => node.key === "m8_debate")).toBe(false);
});

const verdictBase: Verdict = {
  idea_id: "idea-1", version: 1, run_id: "run-1", verdict: "GO", reason: "Stored rationale",
  score: 72, confidence: .76, stability: "BORDERLINE", weakest_dimension: null, scores: [],
  weights: { demand_pain: 20, competition: 15, differentiation: 15, feasibility: 20, risk: 15, learning: 15 },
  gates: { evidence: "pass", feasibility: "pass", risk: "pass", duplicate: "pass" },
  versions: { engine: "rules", rubrics: "v1", profile_weights: "v1" },
};

it.each([["GO", "Go"], ["PIVOT", "Pivot"], ["NO-GO", "No-go"], ["INSUFFICIENT_EVIDENCE", "Insufficient evidence"]] as const)(
  "shows the stored %s outcome and only renders a ring value when evidence permits", (verdict, label) => {
    const { container } = render(<VerdictCard verdict={{ ...verdictBase, verdict }} evidence={[]} />);
    expect(screen.getByText(label)).toBeTruthy();
    expect(screen.getByText("Learning and portfolio value")).toBeTruthy();
    expect(!!container.querySelector(".ring-value")).toBe(verdict !== "INSUFFICIENT_EVIDENCE");
  },
);

const recordedAt = "2026-12-06T12:00:00Z";
const savedIdea = { id: "idea-1", title: "Revision planner" };

it("filters owned evaluation history and compares exact saved versions", async () => {
  const service = api();
  const runs = [2, 1].map((version) => ({
    run_id: `run-${version}`, idea_id: savedIdea.id, idea_version: version,
    workflow: "validate" as const, status: "succeeded" as const, created_at: recordedAt,
  }));
  vi.mocked(service.ideas).mockResolvedValue({ items: [{ idea: savedIdea, created_at: recordedAt }] });
  vi.mocked(service.runPage).mockResolvedValue({ items: runs, next_offset: null });
  vi.mocked(service.run).mockImplementation(async (id) => ({
    ...waiting, run_id: id, workflow: "validate", status: "succeeded",
    verdict: id === "run-1" ? verdictBase : { ...verdictBase, run_id: id, version: 2, verdict: "PIVOT" },
  }));
  const versions = vi.fn();
  render(<History api={service} onIdea={versions} />);
  const first = await screen.findByRole("checkbox", { name: "Compare Revision planner, version 1" });
  const second = screen.getByRole("checkbox", { name: "Compare Revision planner, version 2" });
  fireEvent.click(first);
  fireEvent.click(second);
  const compare = screen.getByRole("link", { name: "Compare selected" });
  expect(new URLSearchParams(compare.getAttribute("href")?.split("?")[1]).get("left")).toBe("idea-1:1");
  fireEvent.click(screen.getAllByRole("button", { name: "Versions" })[0]);
  expect(versions).toHaveBeenCalledWith(savedIdea.id);
  fireEvent.change(screen.getByLabelText("Verdict"), { target: { value: "PIVOT" } });
  expect(screen.getAllByRole("link", { name: "Open verdict" })).toHaveLength(1);
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "other title" } });
  expect(screen.getByText(/No evaluations match/)).toBeTruthy();
});

it("distinguishes missing scores from insufficiency and links retained evidence in a same-idea comparison", async () => {
  const service = api();
  const score = { dimension: "demand_pain" as const, score: 3, confidence: .75, reason: "Cited rating", evidence_ids: ["evidence-1"] };
  const scored = { ...verdictBase, scores: [score] };
  const abstained = { ...verdictBase, version: 2, run_id: "run-2", verdict: "INSUFFICIENT_EVIDENCE" as const,
    score: null, confidence: null, stability: null, gates: { evidence: "fail" as const } };
  const version1 = { version: 1, created_at: recordedAt, text: "Original idea" };
  const version2 = { version: 2, created_at: recordedAt, text: "Refined idea" };
  vi.mocked(service.ideas).mockResolvedValue({ items: [{ idea: savedIdea, created_at: recordedAt }] });
  vi.mocked(service.idea).mockResolvedValue({ idea: savedIdea, versions: [
    { version: version1, run_id: scored.run_id, verdict: scored },
    { version: version2, run_id: abstained.run_id, verdict: abstained },
  ] });
  vi.mocked(service.evaluation).mockImplementation(async (id) => ({
    idea: savedIdea, version: id === "run-1" ? version1 : version2,
    verdict: id === "run-1" ? scored : abstained, reviews: [], challenge_available: false,
    evidence: id === "run-1" ? [{
      evidence_id: "evidence-1", url: "https://example.test/source", source: "Fixture",
      quote: "An observed report.", retrieved_at: recordedAt,
    }] : [],
  }));
  render(<CompareIdeas api={service} query={new URLSearchParams("left=idea-1:1&right=idea-1:2")} />);
  expect(await screen.findByText("3 / 5")).toBeTruthy();
  expect(screen.getByText("Insufficient evidence")).toBeTruthy();
  expect(screen.getAllByText("Score unavailable")).toHaveLength(11);
  expect(screen.getByText("Different")).toBeTruthy();
  const summary = await screen.findByText("Supporting evidence (1)");
  fireEvent.click(summary);
  expect(summary.parentElement?.querySelector("a")?.getAttribute("href")).toBe("https://example.test/source");
});

it("answers a saved clarification on the existing run", async () => {
  const service = api();
  vi.mocked(service.run).mockResolvedValue({
    ...waiting, workflow: "validate", status: "waiting_for_answer",
    clarification_question: "Who has this problem?",
  });
  vi.mocked(service.answerClarification).mockResolvedValue(undefined);
  render(<RunPanel api={service} runId="run-1" back="#/validate" />);
  const field = await screen.findByLabelText("Who has this problem?");
  const answer = "Volunteer tutors in public schools.";
  fireEvent.change(field, { target: { value: answer } });
  fireEvent.click(screen.getByRole("button", { name: "Answer and continue" }));
  await waitFor(() => expect(service.answerClarification).toHaveBeenCalledWith("run-1", answer));
});

it("distinguishes operator development references from unavailable current observations", async () => {
  const service = api();
  const unavailable = { state: "unavailable", passed: null, failed: null };
  vi.mocked(service.metrics).mockRejectedValue(new ApiError(503, "upstream_unavailable"));
  vi.mocked(service.operatorReports).mockResolvedValue({
    ingestion_status: null, retrieval: null, corpus: null, workflow: null, model: null,
    evaluation: {
      measured_at: "2026-12-07T16:00:00Z", mode: "development", state: "unavailable",
      behavior: { state: "passed", passed: 11, failed: 0 },
      retrieval: unavailable, replay: unavailable, drift: unavailable,
      verdict_reference: { state: "unavailable", tuning_inputs: 0, holdout_inputs: 0,
        baseline_holdout_accuracy: null, selected_holdout_accuracy: null },
      retrieval_reference: { recall_at_5: 0.4866, mrr: 0.8876, ndcg_at_5: 0.6106 },
    },
  });
  render(<AgenticOps api={service} />);
  expect(await screen.findByText(/Development retrieval reference/)).toBeTruthy();
  expect(screen.getByText(/0\/12 tuning and 0\/12 holdout/)).toBeTruthy();
  expect(screen.getByText(/Retrieval drift.*Unavailable/)).toBeTruthy();
});

it("shows recorded zero metrics, unknown usage and server-denied operator reports", async () => {
  const service = api();
  const unknown = { total: null, measured: 0, unmeasured: 1, partial: 0 };
  vi.mocked(service.metrics).mockResolvedValue({
    runs: {}, cache_hit_rate: 0, cache_hits: 0, cache_misses: 1, cache_invalid: 0,
    fallbacks: unknown, duration_ms: unknown,
    blocked_injections: { ...unknown, total: 2, measured: 1, unmeasured: 0 },
    approval_decisions: { approved: 1, declined: 2 },
    agent_latency_ms: { demand_pain: { ...unknown, total: 80, measured: 2, unmeasured: 0 } },
    usage: { tokens_in: unknown, tokens_out: unknown, cost_usd: { total: 0, unmeasured: 0, partial: 0 } },
  });
  vi.mocked(service.operatorReports).mockRejectedValue(new ApiError(403, "forbidden"));
  render(<AgenticOps api={service} />);
  expect(await screen.findByText("$0.000000")).toBeTruthy();
  expect(screen.getByText("0%")).toBeTruthy();
  expect(screen.getAllByText("Unavailable")).toHaveLength(3);
  expect(screen.getByText("1 approved ? 2 declined")).toBeTruthy();
  expect(screen.getByText("40 ms")).toBeTruthy();
  expect(await screen.findByText(/Operator access is required/)).toBeTruthy();
  expect(screen.getByText(/No runs have been recorded/)).toBeTruthy();
});
