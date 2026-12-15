import { beforeEach, expect, it, vi } from "vitest";
import { eq } from "drizzle-orm";

const { sendEmail } = vi.hoisted(() => ({ sendEmail: vi.fn() }));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  rateLimit: vi.fn().mockResolvedValue(true),
  sendEmail,
}));

import { db } from "@/lib/db";
import { actionTokens, sessionRegistry, users } from "@/lib/schema";
import { hashPassword } from "@/lib/security";
import { authorizeCredentials } from "@/lib/credentials";
import { describeDb, newUser, track, uniqueEmail, useTestDatabase } from "@/test/db";
import { POST } from "./route";

const call = (body: object) =>
  POST(
    new Request("http://localhost:3000/api/identity", {
      method: "POST",
      headers: { origin: "http://localhost:3000" },
      body: JSON.stringify(body),
    }),
  );
const signIn = (email: string, password: string) =>
  authorizeCredentials({ email, password }, new Request("http://localhost/"));
const tokenFromLastEmail = () =>
  /token=([a-f0-9]+)/.exec(sendEmail.mock.lastCall![2])![1];
const userByEmail = async (email: string) => {
  const [user] = await db().select().from(users).where(eq(users.email, email));
  if (user) track(user.id);
  return user;
};

const PASSWORD = "correct horse battery";
const NEW_PASSWORD = "another long passphrase";

describeDb("identity flows on a real database", () => {
  useTestDatabase();
  beforeEach(() => {
    sendEmail.mockReset().mockResolvedValue(undefined);
    process.env.AUTH_URL = "http://localhost:3000";
    process.env.ALLOW_REGISTRATION = "true";
    process.env.RESEND_API_KEY = "test";
    process.env.EMAIL_FROM = "Folio <test@example.invalid>";
    delete process.env.LOCAL_ACCOUNT_AUTH;
  });

  it("a new account cannot sign in until its email link is opened, then can, with the password typed at sign-up", async () => {
    const email = uniqueEmail();
    const response = await call({ action: "register", email, name: "Ana", password: PASSWORD });
    expect(response.status).toBe(200);

    const pending = await userByEmail(email);
    expect(pending.emailVerified).toBeNull();
    expect(pending.passwordHash).toBeNull();
    expect(await signIn(email, PASSWORD)).toBeNull();

    const verify = await call({ action: "verify", token: tokenFromLastEmail() });
    expect(verify.status).toBe(200);

    const active = await userByEmail(email);
    expect(active.emailVerified).not.toBeNull();
    expect(await signIn(email, PASSWORD)).toMatchObject({ id: active.id });
  });

  it("an email link works once", async () => {
    const email = uniqueEmail();
    await call({ action: "register", email, name: "Ana", password: PASSWORD });
    const token = tokenFromLastEmail();

    expect((await call({ action: "verify", token })).status).toBe(200);
    expect((await call({ action: "verify", token })).status).toBe(400);
  });

  it("an expired link does not activate the account", async () => {
    const email = uniqueEmail();
    await call({ action: "register", email, name: "Ana", password: PASSWORD });
    const user = await userByEmail(email);
    await db()
      .update(actionTokens)
      .set({ expires: new Date(Date.now() - 1000) })
      .where(eq(actionTokens.userId, user.id));

    expect((await call({ action: "verify", token: tokenFromLastEmail() })).status).toBe(400);
    expect((await userByEmail(email)).emailVerified).toBeNull();
  });

  it("signing up with an address that already has an active account changes nothing and sends nothing", async () => {
    const hash = await hashPassword(PASSWORD);
    const owner = await newUser({ emailVerified: new Date(), passwordHash: hash, name: "Owner" });

    const response = await call({ action: "register", email: owner.email, name: "Someone else", password: NEW_PASSWORD });

    expect(response.status).toBe(200);
    expect(sendEmail).not.toHaveBeenCalled();
    const after = await userByEmail(owner.email);
    expect(after.passwordHash).toBe(hash);
    expect(after.name).toBe("Owner");
    expect(await db().select().from(actionTokens).where(eq(actionTokens.userId, owner.id))).toHaveLength(0);
  });

  it("creates no account while registration is closed", async () => {
    delete process.env.ALLOW_REGISTRATION;
    const email = uniqueEmail();

    const response = await call({ action: "register", email, name: "Ana", password: PASSWORD });

    expect(response.status).toBe(503);
    expect(await userByEmail(email)).toBeUndefined();
  });

  it("a reset sets the new password, ends the other sessions and leaves no usable link", async () => {
    const owner = await newUser({ emailVerified: new Date(), passwordHash: await hashPassword(PASSWORD) });
    const later = new Date(Date.now() + 86_400_000);
    await db().insert(sessionRegistry).values([
      { id: crypto.randomUUID(), userId: owner.id, expires: later },
      { id: crypto.randomUUID(), userId: owner.id, expires: later },
    ]);

    await call({ action: "forgot", email: owner.email });
    const token = tokenFromLastEmail();
    expect((await call({ action: "reset", token, password: NEW_PASSWORD })).status).toBe(200);

    expect(await signIn(owner.email, PASSWORD)).toBeNull();
    expect(await signIn(owner.email, NEW_PASSWORD)).toMatchObject({ id: owner.id });
    expect(await db().select().from(sessionRegistry).where(eq(sessionRegistry.userId, owner.id))).toHaveLength(0);
    expect((await call({ action: "reset", token, password: "yet another passphrase" })).status).toBe(400);
  });

  it("a reset link also activates an account that was never verified", async () => {
    const email = uniqueEmail();
    await call({ action: "register", email, name: "Ana", password: PASSWORD });
    await call({ action: "resend", email }); // no password yet, so this sends a set-password link
    expect(sendEmail.mock.lastCall![1]).toMatch(/Reset/);

    expect((await call({ action: "reset", token: tokenFromLastEmail(), password: NEW_PASSWORD })).status).toBe(200);

    expect(await signIn(email, NEW_PASSWORD)).not.toBeNull();
  });

  it("asking to reset an unknown address answers the same way and sends nothing", async () => {
    const response = await call({ action: "forgot", email: uniqueEmail() });
    expect(response.status).toBe(200);
    expect((await response.json()).message).toMatch(/If this address is eligible/);
    expect(sendEmail).not.toHaveBeenCalled();
  });
});
