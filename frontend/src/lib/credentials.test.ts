import { beforeEach, describe, expect, it, vi } from "vitest";

const { rows, rateLimit, verifyPassword } = vi.hoisted(() => ({
  rows: { current: [] as unknown[] },
  rateLimit: vi.fn(),
  verifyPassword: vi.fn(),
}));
vi.mock("@/lib/db", () => ({
  db: () => ({
    select: () => ({ from: () => ({ where: async () => rows.current }) }),
  }),
}));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  rateLimit,
}));
vi.mock("@/lib/security", async (original) => {
  const actual = await original<typeof import("@/lib/security")>();
  verifyPassword.mockImplementation(actual.verifyPassword);
  return { ...actual, verifyPassword };
});

import { hashPassword } from "@/lib/security";
import { authorizeCredentials } from "./credentials";

const attempt = (ip?: string, password = "correct horse battery") =>
  authorizeCredentials(
    { email: "Ana@Example.com", password },
    new Request("http://localhost/api/auth/callback/credentials", {
      headers: ip ? { "x-forwarded-for": `9.9.9.9, ${ip}` } : {},
    }),
  );

describe("password sign-in", () => {
  beforeEach(async () => {
    process.env.DATABASE_URL = "postgres://test";
    rateLimit.mockReset().mockResolvedValue(true);
    verifyPassword.mockClear();
    rows.current = [
      {
        id: "u1",
        name: "Ana",
        email: "ana@example.com",
        image: null,
        emailVerified: new Date(),
        passwordHash: await hashPassword("correct horse battery"),
      },
    ];
  });

  it("signs in a verified account with the right password", async () => {
    expect(await attempt("1.2.3.4")).toMatchObject({ id: "u1" });
  });

  it("counts tries per address and per email, not per email alone", async () => {
    await attempt("1.2.3.4");
    const keys = rateLimit.mock.calls.map((c) => c[0]);
    expect(keys).toEqual([
      "login-ip:1.2.3.4",
      "login:ana@example.com:1.2.3.4",
      "login:ana@example.com",
    ]);
  });

  it("refuses without touching the database when the address is over its limit", async () => {
    rateLimit.mockImplementation(async (key: string) => !key.startsWith("login-ip:"));
    rows.current = [];
    expect(await attempt("1.2.3.4")).toBeNull();
    expect(verifyPassword).not.toHaveBeenCalled();
  });

  it("skips the address limit when there is no proxy address (local development)", async () => {
    await attempt();
    expect(rateLimit.mock.calls.map((c) => c[0])).not.toContain("login-ip:");
  });

  it("still checks a password for an unknown email, so the time does not give it away", async () => {
    rows.current = [];
    expect(await attempt("1.2.3.4")).toBeNull();
    expect(verifyPassword).toHaveBeenCalledOnce();
    // A real hash, so the check does the full amount of work.
    expect(verifyPassword.mock.calls[0][1]).toMatch(
      /^scrypt\$131072\$8\$1\$[a-f0-9]{32}\$[a-f0-9]{128}$/,
    );
  });

  it("does not sign in an unverified account even with the right password", async () => {
    (rows.current[0] as { emailVerified: Date | null }).emailVerified = null;
    expect(await attempt("1.2.3.4")).toBeNull();
    expect(verifyPassword).toHaveBeenCalledOnce();
  });
});
