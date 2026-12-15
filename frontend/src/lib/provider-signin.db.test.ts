import { beforeEach, expect, it } from "vitest";
import { describeDb, newUser, uniqueEmail, useTestDatabase } from "@/test/db";
import { allowSignIn } from "./provider-signin";

const google = { provider: "google" };
const verified = { email_verified: true };

describeDb("signing in with Google, Apple or Microsoft", () => {
  useTestDatabase();
  beforeEach(() => {
    delete process.env.ALLOW_REGISTRATION;
  });

  it("lets an existing account in", async () => {
    const user = await newUser();
    expect(await allowSignIn({ account: google, user, profile: verified })).toBe(true);
  });

  it("matches the email in any case", async () => {
    const user = await newUser();
    const shouting = { email: user.email.toUpperCase() };
    expect(await allowSignIn({ account: google, user: shouting, profile: verified })).toBe(true);
  });

  it("refuses a stranger while registration is closed", async () => {
    const user = { email: uniqueEmail() };
    expect(await allowSignIn({ account: google, user, profile: verified })).toBe(false);
  });

  it("lets a stranger in once registration is open", async () => {
    process.env.ALLOW_REGISTRATION = "true";
    const user = { email: uniqueEmail() };
    expect(await allowSignIn({ account: google, user, profile: verified })).toBe(true);
  });

  it("refuses a Google address Google has not verified, even for an existing account", async () => {
    const user = await newUser();
    expect(await allowSignIn({ account: google, user, profile: { email_verified: false } })).toBe(false);
    expect(await allowSignIn({ account: google, user, profile: {} })).toBe(false);
  });

  it("refuses a provider that returns no email", async () => {
    expect(await allowSignIn({ account: google, user: {}, profile: verified })).toBe(false);
  });

  it("leaves password sign-in to its own checks", async () => {
    expect(await allowSignIn({ account: { provider: "credentials" }, user: {} })).toBe(true);
  });
});
