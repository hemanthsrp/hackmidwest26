import { beforeEach, expect, it, vi } from "vitest";
import { eq } from "drizzle-orm";

const { auth, service } = vi.hoisted(() => ({ auth: vi.fn(), service: vi.fn() }));
vi.mock("@/auth", () => ({ auth }));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  service,
}));

import { db } from "@/lib/db";
import { accounts, actionTokens, sessionRegistry, users } from "@/lib/schema";
import { describeDb, newUser, useTestDatabase } from "@/test/db";
import { DELETE } from "./route";

const remove = (body: unknown, origin = "http://localhost:3000") =>
  DELETE(
    new Request("http://localhost:3000/api/account", {
      method: "DELETE",
      headers: { origin },
      body: JSON.stringify(body),
    }),
  );
const exists = async (id: string) =>
  (await db().select().from(users).where(eq(users.id, id))).length === 1;

describeDb("deleting an account", () => {
  useTestDatabase();
  beforeEach(() => {
    process.env.AUTH_URL = "http://localhost:3000";
    auth.mockReset();
    service.mockReset().mockResolvedValue(new Response("{}", { status: 200 }));
  });

  it("needs a signed-in user", async () => {
    auth.mockResolvedValue(null);
    expect((await remove({ confirmation: "DELETE" })).status).toBe(401);
    expect(service).not.toHaveBeenCalled();
  });

  it("refuses a request from another origin", async () => {
    const user = await newUser();
    auth.mockResolvedValue({ user: { id: user.id } });
    expect((await remove({ confirmation: "DELETE" }, "https://evil.example")).status).toBe(403);
    expect(await exists(user.id)).toBe(true);
  });

  it("needs the word DELETE", async () => {
    const user = await newUser();
    auth.mockResolvedValue({ user: { id: user.id } });
    expect((await remove({ confirmation: "delete" })).status).toBe(400);
    expect(service).not.toHaveBeenCalled();
    expect(await exists(user.id)).toBe(true);
  });

  it("keeps the account when the research data could not be deleted", async () => {
    const user = await newUser();
    auth.mockResolvedValue({ user: { id: user.id } });
    service.mockResolvedValue(new Response("{}", { status: 503 }));
    expect((await remove({ confirmation: "DELETE" })).status).toBe(503);
    expect(await exists(user.id)).toBe(true);

    service.mockRejectedValue(new Error("down"));
    expect((await remove({ confirmation: "DELETE" })).status).toBe(503);
    expect(await exists(user.id)).toBe(true);
  });

  it("deletes the research data first, then the account and everything attached to it", async () => {
    const user = await newUser();
    const other = await newUser();
    await db().insert(sessionRegistry).values({ id: crypto.randomUUID(), userId: user.id, expires: new Date(Date.now() + 1000) });
    await db().insert(accounts).values({ userId: user.id, type: "oidc", provider: "google", providerAccountId: crypto.randomUUID() });
    await db().insert(actionTokens).values({ hash: crypto.randomUUID(), userId: user.id, purpose: "reset", expires: new Date(Date.now() + 1000) });
    auth.mockResolvedValue({ user: { id: user.id } });

    expect((await remove({ confirmation: "DELETE" })).status).toBe(200);

    expect(service).toHaveBeenCalledWith(user.id, "me", { method: "DELETE" });
    expect(await exists(user.id)).toBe(false);
    for (const table of [sessionRegistry, accounts, actionTokens])
      expect(await db().select().from(table).where(eq(table.userId, user.id))).toHaveLength(0);
    expect(await exists(other.id)).toBe(true);
  });
});
