// Drives the real website against the REAL stack (`python -m scripts.real_stack --serve`):
// sign up, onboard, Validate an idea, wait for the fine-tuned model's verdict, then read the
// stored run through the same session. Slow on CPU (minutes), so every wait is generous.
//   IDEAXIS_UI_URL=http://localhost:18730 npm run browser:real
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright-core";

const browser = await chromium.launch({
  executablePath: process.env.IDEAXIS_UI_BROWSER || undefined,
  channel: process.env.IDEAXIS_UI_BROWSER ? undefined : "msedge",
  headless: true,
});
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "reduce" });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const output = process.env.IDEAXIS_UI_SCREENSHOTS;
async function capture(name) {
  if (!output) return;
  await mkdir(output, { recursive: true });
  await page.screenshot({ path: path.join(output, `${name}.png`), animations: "disabled", fullPage: true });
}

try {
  const base = process.env.IDEAXIS_UI_URL || "http://localhost:18730";
  await page.goto(base);
  await page.getByRole("link", { name: "Create an account" }).click();
  const password = `Real-pass-${randomUUID()}`;
  await page.getByLabel("Email").fill(`real.${randomUUID().slice(0, 8)}@example.test`);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("button", { name: "Go to Dashboard" }).click();
  await page.getByRole("heading", { name: /Welcome back/ }).waitFor();
  await capture("real-dashboard");

  const nav = page.getByRole("navigation", { name: "Workspace" });
  await nav.getByRole("link", { name: "Validate", exact: true }).click();
  await page.getByLabel("Idea title").fill("Meeting notes summariser for student project teams");
  await page.getByLabel("Idea description").fill(
    "A tool that turns a student team's meeting notes into action items with owners and deadlines.",
  );
  const posted = page.waitForRequest((r) => new URL(r.url()).pathname === "/api/validate" && r.method() === "POST", { timeout: 600_000 });
  await page.getByRole("button", { name: "Validate an Idea", exact: true }).click();
  // The site asks for an audience and problem only when the idea is vague; handle both paths.
  const asked = await page.getByRole("heading", { name: "Help clarify the idea" })
    .waitFor({ timeout: 8_000 }).then(() => true, () => false);
  if (asked) {
    await page.getByLabel(/^Who would use this idea/).fill("University students in group projects");
    await page.getByLabel(/^What problem would it solve/).fill("Action items from meetings get lost");
    await page.getByRole("button", { name: "Validate an Idea", exact: true }).click();
  }
  await posted;
  console.log("validate submitted; waiting for the fine-tuned model (several minutes on CPU)...");
  await page.getByText("Complete", { exact: true }).waitFor({ timeout: 900_000 });
  const runId = page.url().split("/").at(-1);
  await capture("real-verdict");

  // The stored run shows what the page rendered came from the fine-tuned model and real evidence.
  const run = await (await context.request.get(`${base}/api/runs/${runId}`)).json();
  assert.equal(run.status, "succeeded");
  assert.equal(run.evidence_mode, "live");
  const scores = run.verdict?.scores ?? [];
  const models = new Set(scores.map((s) => s.model));
  console.log(JSON.stringify({
    runId, verdict: run.verdict?.verdict, score: run.verdict?.score, reason: run.verdict?.reason,
    dimensions: scores.map((s) => `${s.dimension}:${s.score}`),
    models: [...models],
  }));
  if (run.verdict?.verdict !== "INSUFFICIENT_EVIDENCE") {
    assert.equal(scores.length, 6);
    assert.ok([...models].every((m) => String(m).startsWith("m10-finetuned:qwen3-1.7b-ft-q4_k_m@")));
    for (const dimension of ["Demand", "Competition", "Differentiation", "Feasibility", "Risk", "Learning"]) {
      await page.getByText(new RegExp(dimension, "i")).first().waitFor({ timeout: 10_000 });
    }
  }
  // Survives a refresh and appears in History.
  await page.reload();
  await page.getByText("Complete", { exact: true }).waitFor({ timeout: 30_000 });
  await nav.getByRole("link", { name: "History" }).click();
  await page.getByRole("heading", { name: "History", exact: true }).waitFor();
  await page.getByText("Meeting notes summariser for student project teams").first().waitFor();
  assert.deepEqual(errors, []);
  console.log("Real-stack browser check passed.");
} finally {
  await browser.close();
}
