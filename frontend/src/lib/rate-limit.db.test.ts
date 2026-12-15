import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { eq } from "drizzle-orm";
import { db } from "@/lib/db";
import { actionTokens, rateLimits, sessionRegistry } from "@/lib/schema";
import { describeDb, newUser, useTestDatabase } from "@/test/db";

const past = () => new Date(Date.now() - 3_600_000);
const future = () => new Date(Date.now() + 3_600_000);
const ids = { old: "old-" + crypto.randomUUID(), live: "live-" + crypto.randomUUID() };

async function seed(userId: string) {
  await db().insert(sessionRegistry).values([
    { id: ids.old, userId, expires: past() },
    { id: ids.live, userId, expires: future() },
  ]);
  await db().insert(actionTokens).values([
    { hash: ids.old, userId, purpose: "reset", expires: past() },
    { hash: ids.live, userId, purpose: "reset", expires: future() },
  ]);
  await db().insert(rateLimits).values([
    { key: ids.old, count: 3, expires: past() },
    { key: ids.live, count: 3, expires: future() },
  ]);
}
const remaining = async () => ({
  sessions: (await db().select().from(sessionRegistry)).map((r) => r.id).filter((id) => Object.values(ids).includes(id)).sort(),
  tokens: (await db().select().from(actionTokens)).map((r) => r.hash).filter((id) => Object.values(ids).includes(id)).sort(),
  limits: (await db().select().from(rateLimits)).map((r) => r.key).filter((id) => Object.values(ids).includes(id)).sort(),
});

describeDb("expired rows are removed", () => {
  useTestDatabase();
  let rateLimit: typeof import("./server").rateLimit;
  beforeEach(async () => {
    vi.resetModules(); // a fresh clean-up clock
    ({ rateLimit } = await import("./server"));
  });
  afterEach(async () => {
    vi.useRealTimers();
    for (const id of Object.values(ids)) await db().delete(rateLimits).where(eq(rateLimits.key, id));
  });

  it("a rate-limit check removes expired sessions, email links and limits, and keeps the live ones", async () => {
    await seed((await newUser()).id);

    await rateLimit("anything");

    expect(await remaining()).toEqual({ sessions: [ids.live], tokens: [ids.live], limits: [ids.live] });
  });

  it("cleans at most once every 10 minutes", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const user = await newUser();
    await rateLimit("first");

    await seed(user.id);
    await rateLimit("again, soon after");
    expect((await remaining()).sessions).toEqual([ids.old, ids.live].sort());

    vi.setSystemTime(Date.now() + 601_000);
    await rateLimit("again, later");
    expect((await remaining()).sessions).toEqual([ids.live]);
  });

  it("still counts attempts when the clean-up fails", async () => {
    const real = db();
    const broken = vi.spyOn(real, "delete").mockImplementation(() => {
      throw new Error("clean-up failed");
    });
    const key = `still-works-${crypto.randomUUID()}`;
    expect(await rateLimit(key, 1)).toBe(true);
    expect(await rateLimit(key, 1)).toBe(false);
    broken.mockRestore();
  });
});
