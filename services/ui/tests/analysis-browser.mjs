import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright-core";

const root = process.env.IDEAXIS_UI_URL || "http://localhost:19020";
const output = process.env.IDEAXIS_UI_SCREENSHOTS;
const browser = await chromium.launch({ channel: "msedge", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, reducedMotion: "reduce" });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (message.type() !== "error") return;
  const resource = message.location().url || "";
  if (!(resource.includes("/events?") && /ERR_CONNECTION_RESET|ERR_ABORTED/.test(message.text()))) {
    errors.push({ resource, message: message.text() });
  }
});

async function capture(name, mobile = false) {
  if (!output) return;
  await mkdir(output, { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: path.join(output, `${name}.png`), animations: "disabled", fullPage: mobile,
    style: mobile ? ".workspace { position: relative; } .workspace .sidebar { position: absolute; bottom: 0; }" : undefined,
  });
}

async function setup() {
  assert.equal((await context.request.get(`${root}/api/runs`)).status(), 401);
  await page.goto(root);
  await page.getByRole("link", { name: "Create an account" }).click();
  const password = randomUUID();
  await page.getByLabel("Email", { exact: true }).fill(`jordan.${randomUUID().slice(0, 8)}@example.test`);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await page.getByLabel("Skills and experience").fill("Python, React");
  await page.getByRole("button", { name: "Education", exact: true }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("button", { name: "Go to Dashboard" }).click();
}

async function validate(title, description) {
  await page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name: "Validate", exact: true }).click();
  await page.getByLabel("Idea title").fill(title);
  await page.getByLabel("Idea description").fill(description);
  await page.getByRole("button", { name: "Validate an Idea", exact: true }).click();
  const live = page.getByRole("heading", { name: "Live Analysis" });
  const clarification = page.getByRole("heading", { name: "Help clarify the idea" });
  await live.or(clarification).waitFor();
  if (await clarification.isVisible()) {
    await page.getByLabel(/^Who would use this idea/).fill("University students");
    await page.getByRole("button", { name: "Validate an Idea", exact: true }).click();
    await live.waitFor();
  }
}

async function results() {
  await page.getByRole("link", { name: "Open results" }).click({ timeout: 90_000 });
}

async function mockVerdict(scenario, label) {
  await validate(`Revision planner ${label}`, `[mock:${scenario}] A revision planner for university students who want to schedule spaced practice sessions across several courses.`);
  await results();
  await page.locator(".ring-label").getByText(label, { exact: true }).waitFor();
}

async function desktopAndMobile() {
  await page.setViewportSize({ width: 390, height: 850 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
}

try {
  await setup();
  const mode = process.env.IDEAXIS_UI_ANALYSIS_MODE;
  if (mode === "discovery" || mode === "challenge") {
    if (mode === "discovery") {
      await page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name: "Discover", exact: true }).click();
      await page.getByLabel("Number of ideas").selectOption("3");
      await page.getByRole("button", { name: "Discover Ideas", exact: true }).click();
      await page.getByRole("button", { name: "Approve and continue" }).waitFor();
      const paused = page.url();
      await page.reload();
      assert.equal(page.url(), paused);
      await page.getByRole("button", { name: "Approve and continue" }).click();
      await page.getByRole("link", { name: "Open results" }).waitFor({ timeout: 90_000 });
      await page.getByRole("list", { name: "Agent states" }).getByText("Completed", { exact: true }).first().waitFor();
      await capture("analysis-completed");
      await desktopAndMobile();
      assert.equal(await page.locator(".agent-network").isVisible(), false);
      await capture("analysis-mobile", true);
      await page.setViewportSize({ width: 1440, height: 960 });
      await results();
      await page.getByRole("heading", { name: "Discovery results" }).waitFor();
      await page.getByRole("link", { name: "Open verdict" }).first().click();
      await page.getByRole("button", { name: "Supporting evidence" }).click();
      await page.getByRole("dialog").getByRole("link").first().waitFor();
      await page.keyboard.press("Escape");
    }

    await validate("Study flashcard scheduling", "Study flashcard scheduling for education and revision");
    if (process.env.IDEAXIS_UI_VALIDATE_APPROVAL === "1") await page.getByRole("button", { name: "Approve and continue" }).click();
    await results();
    await page.getByRole("button", { name: "Challenge a claim" }).click();
    const dialog = page.getByRole("dialog", { name: "Challenge a claim" });
    await dialog.getByLabel("Claim dimension").selectOption("competition");
    await dialog.getByLabel("Review type").selectOption("counterevidence");
    const text = "Study flashcard scheduling already offers education and revision.";
    const runPath = page.url().split("#")[1].split("/");
    const data = await (await context.request.get(`${root}/api/runs/${runPath[3]}`)).json();
    const citation = data.reviews.flatMap((review) => review.evidence).find((item) => item.quote.includes(text));
    assert.ok(citation);
    await dialog.getByRole("checkbox", { name: new RegExp(citation.evidence_id.replace(/[.*+?^$${}()|[\]\\]/g, "\\$&")) }).check();
    await dialog.getByLabel("Literal excerpt").fill(text);
    await capture("analysis-challenge");
    await dialog.getByRole("button", { name: "Submit for critic review" }).click();
    await results();
    await page.getByRole("heading", { name: "Claim challenge: accepted" }).waitFor();
    await page.getByText("Idea evaluation · Version 2", { exact: true }).waitFor();
    await page.getByRole("link", { name: "Original verdict" }).click();
    await page.getByText("Idea evaluation · Version 1", { exact: true }).waitFor();
  } else {
    let reconnects = 0;
    const streamPattern = "**/api/runs/*/events?after=*";
    await page.route(streamPattern, async (route) => {
      reconnects += 1;
      if (reconnects === 1) await route.abort("connectionreset");
      else await route.continue();
    });
    await validate("Revision planner with a timed-out scorer", "[mock:scorer_timeout] A revision planner for university students who want to schedule practice across multiple courses and review sessions.");
    await page.getByRole("list", { name: "Agent states" }).getByText("Running", { exact: true }).first().waitFor();
    assert.ok(reconnects >= 2);
    await capture("analysis-running");
    const current = page.url();
    await page.reload();
    assert.equal(page.url(), current);
    await page.getByText("Failed", { exact: true }).first().waitFor({ timeout: 60_000 });
    await page.unroute(streamPattern);

    await mockVerdict("pivot", "Pivot");
    await capture("verdict-pivot");
    await page.getByRole("button", { name: "What-if analysis" }).click();
    await page.getByText("Hypothetical:", { exact: true }).waitFor();
    await capture("verdict-what-if");
    await page.getByRole("button", { name: "Edit and re-evaluate a new version" }).click();
    await page.getByLabel("Revised idea").fill("[mock:go] A smaller revision planner for one introductory course with a clear spaced practice schedule.");
    await page.getByRole("button", { name: "Create version and evaluate" }).click();
    await results();
    await page.locator(".ring-label").getByText("Go", { exact: true }).waitFor();
    await page.getByText("Idea evaluation · Version 2", { exact: true }).waitFor();
    await capture("verdict-go");
    await desktopAndMobile();
    await capture("verdict-mobile", true);
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.getByText("Evaluation details and versions").click();
    await page.getByRole("link", { name: "Version 1 · Pivot" }).click();
    await page.locator(".ring-label").getByText("Pivot", { exact: true }).waitFor();
    await mockVerdict("no_go", "No-go");
    await capture("verdict-no-go");
    await mockVerdict("insufficient", "Insufficient evidence");
    assert.equal(await page.locator(".ring-value").count(), 0);
    await capture("verdict-insufficient");
    assert.equal(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches), true);
  }
  assert.deepEqual(errors, []);
  console.log(`Analysis browser checks passed (${process.env.IDEAXIS_UI_ANALYSIS_MODE || "verdicts"}).`);
} finally {
  await browser.close();
}
