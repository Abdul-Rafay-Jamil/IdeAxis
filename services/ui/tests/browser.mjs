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
let injectedFailure = false;
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (message.type() !== "error") return;
  const url = message.location().url;
  if (url && new URL(url).pathname === "/api/profile" && message.text().includes("404")) return;
  if (injectedFailure && url && message.text().match(/status of (503|401)/)) return;
  errors.push({ url, message: message.text() });
});

try {
  await page.goto(process.env.IDEAXIS_UI_URL || "http://127.0.0.1:18730");
  await page.getByRole("link", { name: "Create an account" }).click();
  const accountEmail = `maya.${randomUUID().slice(0, 8)}@example.test`;
  await page.getByLabel("Email").fill(accountEmail);
  const password = `Fixture-pass-${randomUUID()}`;
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("button", { name: "Go to Dashboard" }).click();
  await page.getByRole("heading", { name: "Welcome back, Maya." }).waitFor();
  await page.getByText(/^No ideas yet/).waitFor();

  const nav = page.getByRole("navigation", { name: "Workspace" });
  await nav.getByRole("button", { name: "Settings" }).click();
  const preferences = page.getByRole("dialog", { name: "Profile preferences" });
  await preferences.getByLabel(/^Interests/).fill("Education, developer tools");
  await preferences.getByLabel(/^Skills/).fill("Python, React, SQL");
  await preferences.getByLabel("Hours per week").fill("10");
  await preferences.getByRole("button", { name: "Save preferences" }).click();
  await preferences.waitFor({ state: "hidden" });

  await page.getByRole("button", { name: "Validate an Idea", exact: true }).click();
  await page.getByLabel("Your idea").fill("Study flashcard scheduling for education and revision");
  await page.getByRole("button", { name: "Start evaluation" }).click();
  await page.getByText("Complete", { exact: true }).waitFor({ timeout: 45_000 });
  await page.getByRole("link", { name: "Back to Dashboard" }).click();

  await nav.getByRole("link", { name: "Dashboard" }).focus();
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement?.textContent?.trim()), "Discover");
  assert.notEqual(await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle), "none");
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Discover opportunities" }).waitFor();
  assert.equal(await page.getByLabel(/^Interests/).inputValue(), "Education, developer tools");
  assert.equal(await page.locator("details").getAttribute("open"), null);

  await page.getByRole("button", { name: "More ideas" }).click();
  const submitted = page.waitForRequest((request) => new URL(request.url()).pathname === "/api/discover" && request.method() === "POST");
  await page.getByRole("button", { name: "Discover opportunities" }).click();
  assert.deepEqual((await submitted).postDataJSON(), { max_ideas: 3 });
  await page.getByRole("button", { name: "Approve and continue" }).waitFor();
  await nav.getByRole("link", { name: "Dashboard" }).click();
  const active = page.getByRole("region", { name: "Ongoing Evaluations" });
  await active.getByText("Approval needed").waitFor();
  const output = process.env.IDEAXIS_UI_SCREENSHOTS;
  if (output) {
    await mkdir(output, { recursive: true });
    await page.screenshot({ path: path.join(output, "ideaxis-dashboard-active.png"), animations: "disabled" });
  }
  await active.getByRole("link", { name: "Open evaluation" }).click();
  await page.getByRole("button", { name: "Approve and continue" }).click();
  await page.getByText("Complete", { exact: true }).waitFor({ timeout: 90_000 });

  await page.getByRole("link", { name: "Back to Discover" }).click();
  await page.getByRole("heading", { name: "Discover opportunities" }).waitFor();
  await page.evaluate(() => document.fonts.ready);
  if (output) {
    await mkdir(output, { recursive: true });
    await page.screenshot({ path: path.join(output, "ideaxis-discover.png"), animations: "disabled" });
  }
  await nav.getByRole("link", { name: "Dashboard" }).click();
  await page.getByText("No evaluations in progress.").waitFor();
  if (output) {
    await page.screenshot({ path: path.join(output, "ideaxis-dashboard.png"), animations: "disabled" });
  }
  await page.getByRole("link", { name: "View all in History" }).click();
  await page.getByRole("heading", { name: "History", exact: true }).waitFor();
  await page.getByRole("button", { name: /Study flashcard scheduling for education and revision/ }).click();
  await page.getByRole("dialog", { name: "Idea details" }).getByText(/Version 1/).waitFor();
  await page.keyboard.press("Escape");
  await nav.getByRole("link", { name: "Dashboard" }).click();
  injectedFailure = true;
  const ideasPath = "**/api/ideas";
  await page.route(ideasPath, (route) => route.fulfill({ status: 503, json: { error: { code: "upstream_unavailable" } } }));
  await page.reload();
  await page.getByRole("alert").getByText(/temporarily unavailable/).waitFor();
  await page.unroute(ideasPath);
  await page.getByRole("button", { name: "Try again" }).click();
  await page.getByRole("region", { name: "Recent Ideas" }).locator("li").first().waitFor();
  await nav.getByRole("button", { name: "Compare" }).click();
  const compare = page.getByRole("dialog", { name: "Compare ideas" });
  await compare.getByLabel("First idea").selectOption({ index: 1 });
  await compare.getByLabel("Second idea").selectOption({ index: 1 });
  await compare.getByText(/^Stored verdicts from version/).waitFor();
  await page.keyboard.press("Escape");

  for (const width of [1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 850 });
    for (const target of ["Dashboard", "Discover"]) {
      await nav.getByRole("link", { name: target, exact: true }).click();
      await page.getByRole("heading", { name: target === "Dashboard" ? "Welcome back, Maya." : "Discover opportunities" }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, `${target} at ${width}px`);
      if (output && width === 390 && target === "Dashboard") {
        await page.screenshot({ path: path.join(output, "ideaxis-dashboard-mobile.png"), animations: "disabled", fullPage: true });
      }
    }
  }

  assert.equal(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches), true);
  await page.setViewportSize({ width: 1366, height: 768 });
  await nav.getByRole("link", { name: "Dashboard" }).click();
  assert.equal(await page.locator(".orbital-halo").evaluate((element) => getComputedStyle(element).animationName), "none");
  for (const action of [page.getByRole("link", { name: "Discover Ideas", exact: true }), page.getByRole("button", { name: "Validate an Idea", exact: true })]) {
    const bounds = await action.boundingBox();
    assert.ok(bounds && bounds.y + bounds.height < 768);
  }
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Welcome back", exact: true }).waitFor();
  await page.getByLabel("Email", { exact: true }).fill(accountEmail);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "Welcome back, Maya." }).waitFor();
  await page.route("**/api/runs?limit=50", (route) => route.fulfill({ status: 401, json: { error: { code: "unauthenticated" } } }));
  await nav.getByRole("link", { name: "Discover" }).click();
  await nav.getByRole("link", { name: "Dashboard" }).click();
  await page.getByText("Your session ended. Sign in to continue.").waitFor();
  assert.deepEqual(errors, []);
  console.log("Browser checks passed: new account, saved profile, idea details, history, active Discover approval, service failure recovery, expired session, keyboard focus and four viewport widths.");
} finally {
  await browser.close();
}
