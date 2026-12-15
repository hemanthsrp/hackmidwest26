import { beforeEach, describe, expect, it, vi } from "vitest";

const { auth } = vi.hoisted(() => ({ auth: vi.fn() }));
vi.mock("@/auth", () => ({ auth }));
vi.mock("@/lib/server", async (original) => ({
  ...(await original<typeof import("@/lib/server")>()),
  rateLimit: vi.fn().mockResolvedValue(true),
}));

import { GET } from "./route";

describe("research route", () => {
  beforeEach(() => {
    auth.mockReset();
    vi.unstubAllGlobals();
    delete process.env.RESEARCH_API_URL;
  });

  it("forwards an authenticated live request to the v0 assessment boundary", async () => {
    auth.mockResolvedValue({ user: { id: "user-1" } });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ symbol: "AAPL", data_mode: "live" }), {
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET(
      new Request(
        "http://localhost:3000/api/research?symbol=aapl&mode=live&horizon=7d&risk_profile=growth",
      ),
    );

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://127.0.0.1:8000/v0/research-assessments");
    expect(JSON.parse(init.body)).toEqual({
      symbol: "AAPL",
      mode: "live",
      preferences: { horizon: "7d", risk_profile: "growth" },
    });
  });

  it("waits longer than research-api's 90 s ingest wait for a live answer", async () => {
    auth.mockResolvedValue({ user: { id: "user-1" } });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("{}", { status: 200 })),
    );
    const timeout = vi.spyOn(AbortSignal, "timeout");

    await GET(
      new Request("http://localhost:3000/api/research?symbol=AAPL&mode=live"),
    );

    expect(timeout).toHaveBeenCalledWith(expect.any(Number));
    expect(timeout.mock.calls[0][0]).toBeGreaterThan(90_000);
    timeout.mockRestore();
  });

  it("does not forward live research without a session", async () => {
    auth.mockResolvedValue(null);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET(
      new Request("http://localhost:3000/api/research?symbol=AAPL&mode=live"),
    );

    expect(response.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
