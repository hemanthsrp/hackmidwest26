import { beforeEach, expect, it, vi } from "vitest";
import { eq } from "drizzle-orm";

const { auth } = vi.hoisted(() => ({ auth: vi.fn() }));
vi.mock("@/auth", () => ({ auth }));

import { db } from "@/lib/db";
import { accounts } from "@/lib/schema";
import { hashPassword } from "@/lib/security";
import { describeDb, newUser, useTestDatabase } from "@/test/db";
import { DELETE } from "./route";

const unlink = (provider: string) =>
  DELETE(
    new Request("http://localhost:3000/api/providers", {
      method: "DELETE",
      headers: { origin: "http://localhost:3000" },
      body: JSON.stringify({ provider }),
    }),
  );
const link = (userId: string, provider: string) =>
  db().insert(accounts).values({ userId, type: "oidc", provider, providerAccountId: crypto.randomUUID() });
const linked = async (userId: string) =>
  (await db().select().from(accounts).where(eq(accounts.userId, userId))).map((a) => a.provider);

describeDb("unlinking a sign-in provider", () => {
  useTestDatabase();
  beforeEach(() => {
    process.env.AUTH_URL = "http://localhost:3000";
    auth.mockReset();
  });

  it("will not remove the only way to sign in", async () => {
    const user = await newUser();
    await link(user.id, "google");
    auth.mockResolvedValue({ user: { id: user.id } });

    expect((await unlink("google")).status).toBe(400);
    expect(await linked(user.id)).toEqual(["google"]);
  });

  it("removes one of two providers", async () => {
    const user = await newUser();
    await link(user.id, "google");
    await link(user.id, "apple");
    auth.mockResolvedValue({ user: { id: user.id } });

    expect((await unlink("google")).status).toBe(200);
    expect(await linked(user.id)).toEqual(["apple"]);
  });

  it("removes the only provider when the account has a password", async () => {
    const user = await newUser({ passwordHash: await hashPassword("correct horse battery") });
    await link(user.id, "google");
    auth.mockResolvedValue({ user: { id: user.id } });

    expect((await unlink("google")).status).toBe(200);
    expect(await linked(user.id)).toEqual([]);
  });

  it("refuses an unknown provider name", async () => {
    const user = await newUser();
    auth.mockResolvedValue({ user: { id: user.id } });
    expect((await unlink("facebook")).status).toBe(400);
  });

  it("needs a signed-in user", async () => {
    auth.mockResolvedValue(null);
    expect((await unlink("google")).status).toBe(401);
  });
});
