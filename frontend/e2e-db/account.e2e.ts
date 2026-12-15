import { createServer, type Server } from "node:http";
import { createHash, randomBytes } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";
import { hashPassword } from "../src/lib/security";
import { researchApiPort } from "../playwright.db.config";

// The account pages in a real browser, against the real database. Email links are
// planted in the database (the email itself is covered by send-email.test.ts).
test.skip(!process.env.TEST_DATABASE_URL, "needs TEST_DATABASE_URL");

const PASSWORD = "correct horse battery";
const NEW_PASSWORD = "another long passphrase";
const sql = postgres(process.env.TEST_DATABASE_URL ?? "postgres://unused", { max: 2 });
const created: string[] = [];

async function newUser(active: boolean) {
  const email = `e2e-${randomBytes(6).toString("hex")}@example.invalid`;
  const [user] = await sql`
    insert into app_users (id, email, name, password_hash, email_verified)
    values (${crypto.randomUUID()}, ${email}, 'Ana Test', ${active ? await hashPassword(PASSWORD) : null}, ${active ? new Date() : null})
    returning id, email`;
  created.push(user.id);
  return { id: user.id as string, email: user.email as string };
}

async function plantLink(userId: string, purpose: "verify" | "reset", passwordHash: string | null = null) {
  const raw = randomBytes(32).toString("hex");
  await sql`
    insert into action_tokens (hash, user_id, purpose, password_hash, expires)
    values (${createHash("sha256").update(raw).digest("hex")}, ${userId}, ${purpose}, ${passwordHash}, ${new Date(Date.now() + 600_000)})`;
  return raw;
}

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/login", { waitUntil: "networkidle" }); // the form works once hydrated
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

// Stands in for the research API: records what the app asks of it.
const researchCalls: string[] = [];
let researchApi: Server;
// Sign-in attempts are counted per address in the database; every test here comes from
// the same address, so start and finish with a clean count (keys are hashed, so clear all).
const forgetAttempts = () => sql`delete from rate_limits`;
test.beforeAll(async () => {
  await forgetAttempts();
  researchApi = createServer((request, response) => {
    researchCalls.push(`${request.method} ${request.url}`);
    response.setHeader("Content-Type", "application/json").end("{}");
  });
  await new Promise<void>((resolve) => researchApi.listen(researchApiPort, "127.0.0.1", resolve));
});
test.afterAll(async () => {
  researchApi.close();
  await forgetAttempts();
  if (created.length) await sql`delete from app_users where id = any(${created})`;
  await sql.end();
});

test("a wrong password is refused with a message, the right one signs in", async ({ page }) => {
  const user = await newUser(true);

  await signIn(page, user.email, "not the password");
  await expect(page.getByRole("status")).toContainText("Unable to sign in");
  await expect(page).toHaveURL(/\/login/);

  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page).not.toHaveURL(/\/login/);
});

test("an unverified account cannot sign in until its email link is opened, and the link works once", async ({ page }) => {
  const pending = await newUser(false);
  const token = await plantLink(pending.id, "verify", await hashPassword(PASSWORD));

  await signIn(page, pending.email, PASSWORD);
  await expect(page.getByRole("status")).toContainText("Unable to sign in");

  await page.goto(`/login?flow=verify&token=${token}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Verify email" }).click();
  await expect(page.getByRole("status")).toContainText("Email verified");

  await page.getByRole("button", { name: "Verify email" }).click();
  await expect(page.getByRole("status")).toContainText("expired or was already used");

  await signIn(page, pending.email, PASSWORD);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
});

test("a reset link sets a new password: the old one stops working, the new one signs in", async ({ page }) => {
  const user = await newUser(true);
  const token = await plantLink(user.id, "reset");

  await page.goto(`/login?flow=reset&token=${token}`, { waitUntil: "networkidle" });
  await page.getByLabel("Password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("status")).toContainText("Password reset");

  await signIn(page, user.email, PASSWORD);
  await expect(page.getByRole("status")).toContainText("Unable to sign in");
  await page.getByLabel("Password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
});

test("deleting the account needs the word DELETE, then removes the account and signs out", async ({ page }) => {
  const user = await newUser(true);
  await signIn(page, user.email, PASSWORD);
  await page.getByRole("button", { name: /Account settings/ }).click();
  await page.getByRole("button", { name: "Data & privacy" }).click();

  const remove = page.getByRole("button", { name: "Delete my account" });
  await expect(remove).toBeDisabled();
  await page.getByLabel("Confirmation").fill("delete");
  await expect(remove).toBeDisabled();
  await page.getByLabel("Confirmation").fill("DELETE");
  const deleted = page.waitForResponse((r) => r.url().endsWith("/api/account") && r.request().method() === "DELETE");
  await remove.click();
  expect((await deleted).status()).toBe(200);
  // The browser is signed out: the session cookie is gone.
  await expect
    .poll(async () => (await page.context().cookies()).some((c) => c.name.includes("session-token")))
    .toBe(false);
  expect(researchCalls).toContain("DELETE /v1/me");
  expect(await sql`select 1 from app_users where id = ${user.id}`).toHaveLength(0);

  await signIn(page, user.email, PASSWORD);
  await expect(page.getByRole("status")).toContainText("Unable to sign in");
});
