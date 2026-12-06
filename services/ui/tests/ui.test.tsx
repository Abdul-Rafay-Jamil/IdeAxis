import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, client, parseRoute, tags, type Client, type Profile, type Run } from "../src/api";
import { Dashboard } from "../src/dashboard";
import { Discover } from "../src/discover";
import { RunPanel } from "../src/run";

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
    ideas: vi.fn().mockResolvedValue({ items: [] }),
    idea: vi.fn(),
    run: vi.fn().mockResolvedValue(waiting),
    discover: vi.fn().mockResolvedValue({ run_id: waiting.run_id, status: waiting.status }),
    validate: vi.fn(),
    approve: vi.fn().mockResolvedValue({ run_id: waiting.run_id, status: "queued" }),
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
    expect(screen.getByText("Advanced preferences").closest("details")?.open).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "More ideas" }));
    expect(screen.getByText("This run will require your approval.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Discover opportunities" }));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith("run-1"));
    expect(service.saveProfile).not.toHaveBeenCalled();
    expect(service.discover).toHaveBeenCalledWith({ max_ideas: 3 }, expect.any(String));
  });

  it("saves changed interests and objective before Discover and reuses the retry key", async () => {
    const service = api();
    vi.mocked(service.discover).mockRejectedValueOnce(new ApiError(503, "upstream_unavailable"));
    const saved = { ...profile, interests: ["Design", "Education"], goal: "startup" as const };
    vi.mocked(service.saveProfile).mockResolvedValue(saved);
    const onProfile = vi.fn();
    render(<Discover api={service} profile={profile} onProfile={onProfile} onRun={vi.fn()} onSettings={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/^Interests/), { target: { value: "Design, Education, Design" } });
    fireEvent.click(screen.getByRole("radio", { name: "Startup" }));
    fireEvent.click(screen.getByRole("button", { name: "Discover opportunities" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(onProfile).toHaveBeenCalledWith(saved);
    expect(service.saveProfile).toHaveBeenCalledWith({
      interests: saved.interests, skills: profile.skills, goal: saved.goal,
      hours_per_week: 8, weeks_available: 10, team_size: 1, compute: "laptop",
    });
    fireEvent.click(screen.getByRole("button", { name: "Discover opportunities" }));
    await waitFor(() => expect(service.discover).toHaveBeenCalledTimes(2));
    expect(vi.mocked(service.discover).mock.calls[0]).toEqual(vi.mocked(service.discover).mock.calls[1]);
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
  expect(tags(" Education, , Python, Education ")).toEqual(["Education", "Python"]);
});
