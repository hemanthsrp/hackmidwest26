import { describe, expect, it, vi } from "vitest";

const { auth, rateLimit, service } = vi.hoisted(() => ({
  auth: vi.fn(),
  rateLimit: vi.fn(),
  service: vi.fn(),
}));
vi.mock("@/auth", () => ({ auth }));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  rateLimit,
  service,
}));

import { GET } from "./route";

describe("service proxy", () => {
  it("limits each signed-in user and does not call the service past the limit", async () => {
    auth.mockResolvedValue({ user: { id: "user-1" } });
    rateLimit.mockResolvedValue(false);
    const response = await GET(new Request("http://localhost:3000/api/service/portfolio"), {
      params: Promise.resolve({ path: ["portfolio"] }),
    });
    expect(response.status).toBe(429);
    expect(rateLimit).toHaveBeenCalledWith("service:user-1", 120, 60);
    expect(service).not.toHaveBeenCalled();
  });

  it("passes quotes and charts for any exchange's ticker, and nothing that is not a ticker", async () => {
    auth.mockResolvedValue({ user: { id: "user-1" } });
    rateLimit.mockResolvedValue(true);
    service.mockImplementation(async () => new Response("{}", { status: 200 })); // a body can be read once
    const call = (path: string[]) =>
      GET(new Request(`http://localhost:3000/api/service/${path.join("/")}`), { params: Promise.resolve({ path }) });

    for (const path of [["quotes", "7203.T"], ["quotes", "search"], ["stocks", "MC.PA", "history"], ["stocks", "AAPL"]])
      expect((await call(path)).status, path.join("/")).toBe(200);
    for (const path of [["quotes", "../x"], ["quotes", "a_b"], ["stocks", "7203.T"], ["quotes", "7203.T", "extra"]])
      expect((await call(path)).status, path.join("/")).toBe(404);
  });
});
