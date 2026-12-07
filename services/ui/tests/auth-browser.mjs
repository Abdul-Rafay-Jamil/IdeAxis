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
const context = await browser.newContext({ viewport: { width: 1440, height: 960 } });
const page = await context.newPage();
const url = process.env.IDEAXIS_UI_URL || "http://localhost:18732";
const email = `taylor.${randomUUID().slice(0, 8)}@example.test`;
const password = randomUUID();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (["error", "warning"].includes(message.type())) {
    const target = message.location().url;
    if (target && ["/api/auth/session", "/api/auth/session/register"].includes(new URL(target).pathname)
      && /status of (401|409)/.test(message.text())) return;
    errors.push({ target, message: message.text() });
  }
});

async function capture(filename) {
  const output = process.env.IDEAXIS_UI_SCREENSHOTS;
  if (!output) return;
  await mkdir(output, { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(output, filename), animations: "disabled" });
}

async function fillAccount() {
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
}

try {
  await page.goto(url);
  await page.getByRole("heading", { name: "Welcome back", exact: true }).waitFor();
  await capture("ideaxis-login.png");
  await page.getByLabel("Email").focus();
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.id), "password");
  assert.notEqual(await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle), "none");
  await page.getByRole("button", { name: "Show password", exact: true }).click();
  assert.equal(await page.getByLabel("Password", { exact: true }).getAttribute("type"), "text");
  await page.getByRole("button", { name: "Hide password", exact: true }).click();
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByRole("heading", { name: "Create your account" }).waitFor();
  await capture("ideaxis-onboarding-account.png");
  await fillAccount();
  await page.getByLabel("Confirm password", { exact: true }).fill("does not match");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("alert").getByText("Passwords must match.").waitFor();
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("heading", { name: "Tell us about yourself" }).waitFor();
  const cookie = (await context.cookies()).find((entry) => entry.name === "__Host-ideaxis-session");
  assert.equal(cookie?.httpOnly && cookie?.secure && cookie?.sameSite === "Strict", true);
  await page.reload();
  await page.getByRole("heading", { name: "Tell us about yourself" }).waitFor();
  await page.getByLabel("Skills and experience").fill("Python, data analysis");
  await page.getByRole("button", { name: "Education", exact: true }).click();
  await capture("ideaxis-onboarding-interests.png");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("heading", { name: "Define your goals and resources" }).waitFor();
  await page.reload();
  await page.getByRole("heading", { name: "Define your goals and resources" }).waitFor();
  await page.getByLabel("Hours per week").fill("12");
  await page.getByRole("button", { name: "Back" }).click();
  assert.equal(await page.getByLabel("Skills and experience").inputValue(), "Python, data analysis");
  assert.equal(await page.getByLabel("Interests and domains").inputValue(), "Education");
  await page.getByRole("button", { name: "Continue" }).click();
  assert.equal(await page.getByLabel("Hours per week").inputValue(), "12");
  await capture("ideaxis-onboarding-goals.png");
  await page.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await page.locator(".sphere-mesh").evaluate((mesh) => getComputedStyle(mesh).animationName), "none");
  for (const width of [1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 850 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  }
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("heading", { name: "Your workspace is ready" }).waitFor();
  await capture("ideaxis-onboarding-complete.png");
  await page.getByRole("button", { name: "Go to Dashboard" }).click();
  await page.getByRole("heading", { name: "Welcome back, Taylor." }).waitFor();
  await page.reload();
  await page.getByRole("heading", { name: "Welcome back, Taylor." }).waitFor();
  await page.getByRole("link", { name: "Profile & Settings" }).click();
  await page.getByLabel("Hours per week").fill("14");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await page.getByText("Preferences saved.").waitFor();
  assert.equal((await (await context.request.get(`${url}/api/profile`)).json()).hours_per_week, 14);
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Welcome back", exact: true }).waitFor();
  assert.equal((await context.request.get(`${url}/api/profile`)).status(), 401);
  await page.getByRole("link", { name: "Create an account" }).click();
  await fillAccount();
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("alert").getByText("An account already exists for this email.").waitFor();
  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await fillAccount();
  await page.getByLabel("Password", { exact: true }).fill("incorrect password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("alert").getByText("The email or password is incorrect.").waitFor();
  await fillAccount();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "Welcome back, Taylor." }).waitFor();
  assert.equal((await (await context.request.get(`${url}/api/profile`)).json()).hours_per_week, 14);
  assert.deepEqual(errors, []);
  console.log("Browser auth checks passed, including refresh recovery, profile edits, logout, protected routes, relogin, and accessibility checks.");
} finally {
  await browser.close();
}
