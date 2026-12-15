import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { sendEmail } from "./server";

const fetchMock = vi.fn();

beforeEach(() => {
  process.env.RESEND_API_KEY = "re_test_key";
  process.env.EMAIL_FROM = "Folio <hello@example.invalid>";
  fetchMock.mockReset().mockResolvedValue(new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

it("posts the message to Resend with the key, sender, recipient, subject and text", async () => {
  await sendEmail("ana@example.invalid", "Verify", "Open the link");

  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("https://api.resend.com/emails");
  expect(init.method).toBe("POST");
  expect(init.headers).toMatchObject({ Authorization: "Bearer re_test_key", "Content-Type": "application/json" });
  expect(JSON.parse(init.body)).toEqual({
    from: "Folio <hello@example.invalid>",
    to: ["ana@example.invalid"],
    subject: "Verify",
    text: "Open the link",
  });
});

it("gives up after 10 seconds instead of hanging the request", async () => {
  const timeout = vi.spyOn(AbortSignal, "timeout");
  await sendEmail("ana@example.invalid", "s", "t");
  expect(timeout).toHaveBeenCalledWith(10000);
  expect(fetchMock.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
  timeout.mockRestore();
});

it("fails when Resend rejects the message, so the caller does not report a sent email", async () => {
  fetchMock.mockResolvedValue(new Response("{}", { status: 422 }));
  await expect(sendEmail("ana@example.invalid", "s", "t")).rejects.toThrow("Email delivery failed");
});

it.each(["RESEND_API_KEY", "EMAIL_FROM"])("refuses to send without %s and contacts no one", async (name) => {
  delete process.env[name];
  await expect(sendEmail("ana@example.invalid", "s", "t")).rejects.toThrow("not configured");
  expect(fetchMock).not.toHaveBeenCalled();
});
