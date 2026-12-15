import { beforeEach, describe, expect, it, vi } from "vitest";

const { rateLimit, db } = vi.hoisted(() => ({
  rateLimit: vi.fn(),
  db: vi.fn(),
}));
vi.mock("@/lib/db", () => ({ db }));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  rateLimit,
}));

import { POST } from "./route";

const post = (ip?: string) =>
  POST(
    new Request("http://localhost:3000/api/identity", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        ...(ip ? { "x-forwarded-for": ip } : {}),
      },
      body: JSON.stringify({ action: "forgot", email: "ana@example.com" }),
    }),
  );

describe("identity route", () => {
  beforeEach(() => {
    process.env.DATABASE_URL = "postgres://test";
    process.env.AUTH_URL = "http://localhost:3000";
    rateLimit.mockReset().mockResolvedValue(true);
    db.mockReset();
  });

  it("stops an address that has used its attempts before any account work", async () => {
    rateLimit.mockResolvedValue(false);
    const response = await post("1.2.3.4");
    expect(response.status).toBe(429);
    expect(rateLimit).toHaveBeenCalledWith("identity-ip:1.2.3.4", 20);
    expect(db).not.toHaveBeenCalled();
  });

  it("does not apply the address limit when there is no proxy address", async () => {
    rateLimit.mockResolvedValue(false); // the per-email limit then answers
    const response = await post();
    expect(response.status).toBe(429);
    expect(rateLimit.mock.calls.map((c) => c[0])).toEqual([
      "identity:ana@example.com",
    ]);
  });
});
