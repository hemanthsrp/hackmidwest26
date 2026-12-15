import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const settings = [
  "AUTH_GOOGLE_ID",
  "AUTH_APPLE_ID",
  "AUTH_MICROSOFT_ENTRA_ID_ID",
] as const;

beforeEach(() => {
  vi.resetModules();
  for (const name of settings) delete process.env[name];
  delete process.env.DATABASE_URL;
  process.env.AUTH_SECRET = "test-secret-not-used-anywhere-else";
  process.env.AUTH_URL = "https://folio.example.invalid";
});
afterEach(() => {
  for (const name of settings) delete process.env[name];
});

// What the login page's getProviders() reads: /api/auth/providers.
async function listed() {
  const { handlers } = await import("./auth");
  const response = await handlers.GET(
    new NextRequest("https://folio.example.invalid/api/auth/providers"),
  );
  return (await response.json()) as Record<string, { callbackUrl: string }>;
}

it("offers password sign-in only when no provider is configured", async () => {
  expect(Object.keys(await listed())).toEqual(["credentials"]);
});

it("offers each provider only when its client id is set", async () => {
  process.env.AUTH_GOOGLE_ID = "google-id";
  expect(Object.keys(await listed()).sort()).toEqual(["credentials", "google"]);

  vi.resetModules();
  process.env.AUTH_APPLE_ID = "apple-id";
  process.env.AUTH_MICROSOFT_ENTRA_ID_ID = "microsoft-id";
  expect(Object.keys(await listed()).sort()).toEqual([
    "apple",
    "credentials",
    "google",
    "microsoft-entra-id",
  ]);
});

it("sends each provider back to this site's own callback address", async () => {
  process.env.AUTH_GOOGLE_ID = "google-id";
  process.env.AUTH_APPLE_ID = "apple-id";
  process.env.AUTH_MICROSOFT_ENTRA_ID_ID = "microsoft-id";

  const providers = await listed();

  for (const id of ["google", "apple", "microsoft-entra-id"])
    expect(providers[id].callbackUrl).toBe(
      `https://folio.example.invalid/api/auth/callback/${id}`,
    );
});
