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
page.on("console", (message) => {
  if (message.type() !== "error") return;
  const url = message.location().url;
  if (url && new URL(url).pathname === "/api/profile" && message.text().includes("404")) return;
  errors.push({ url, message: message.text() });
});

try {
  await page.goto(process.env.IDEAXIS_UI_URL || "http://127.0.0.1:18730");
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByLabel("Email").fill(`maya.${randomUUID().slice(0, 8)}@example.test`);
  const password = `Fixture-pass-${randomUUID()}`;
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("button", { name: "Go to Dashboard" }).click();
  await page.getByRole("heading", { name: "Welcome back, Maya." }).waitFor();
  await page.getByRole("heading", { name: "No evaluations yet" }).waitFor();

  const nav = page.getByRole("navigation", { name: "Workspace" });
  await nav.getByRole("button", { name: "Settings" }).click();
  const preferences = page.getByRole("dialog", { name: "Profile preferences" });
  await preferences.getByLabel(/^Interests/).fill("Education, developer tools");
  await preferences.getByLabel(/^Skills/).fill("Python, React, SQL");
  await preferences.getByLabel("Hours per week").fill("10");
  await preferences.getByRole("button", { name: "Save preferences" }).click();
  await preferences.waitFor({ state: "hidden" });

  await page.getByRole("button", { name: /Validate an idea/ }).click();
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
  await page.getByRole("button", { name: "Approve and continue" }).click();
  await page.getByText("Complete", { exact: true }).waitFor({ timeout: 90_000 });

  await page.getByRole("link", { name: "Back to Discover" }).click();
  await page.getByRole("heading", { name: "Discover opportunities" }).waitFor();
  await page.evaluate(() => document.fonts.ready);
  const output = process.env.IDEAXIS_UI_SCREENSHOTS;
  if (output) {
    await mkdir(output, { recursive: true });
    await page.screenshot({ path: path.join(output, "ideaxis-discover.png"), animations: "disabled" });
  }
  await nav.getByRole("link", { name: "Dashboard" }).click();
  await page.getByText("Opportunity discovery", { exact: true }).waitFor();
  await page.getByText("Study flashcard scheduling for education and revision", { exact: true }).waitFor();
  if (output) {
    await page.screenshot({ path: path.join(output, "ideaxis-dashboard.png"), animations: "disabled" });
  }

  for (const width of [1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 850 });
    for (const target of ["Dashboard", "Discover"]) {
      await nav.getByRole("link", { name: target, exact: true }).click();
      await page.getByRole("heading", { name: target === "Dashboard" ? "Welcome back, Maya." : "Discover opportunities" }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, `${target} at ${width}px`);
    }
  }

  assert.equal(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches), true);
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Welcome back", exact: true }).waitFor();
  assert.deepEqual(errors, []);
  console.log("Browser checks passed: account setup, history, keyboard focus, real Discover approval and completion, four viewport widths, and no unexpected console errors.");
} finally {
  await browser.close();
}
