import { lt, sql } from "drizzle-orm";
import { db } from "./db";
import { actionTokens, rateLimits, sessionRegistry } from "./schema";
import { assertion, tokenHash } from "./security";
let lastPrune = 0;
// A row past its expiry does nothing: a rate-limit window restarts, a session or an
// email link is refused. Removing them only stops the tables growing for ever (a row
// per sign-in, per email link, per address and email tried). Every sign-in and sign-up
// passes rateLimit, so it carries the clean-up, at most every 10 minutes per process.
async function pruneExpired() {
  if (Date.now() - lastPrune < 600_000) return;
  lastPrune = Date.now();
  const now = new Date();
  await db().delete(rateLimits).where(lt(rateLimits.expires, sql`now()`));
  await db().delete(sessionRegistry).where(lt(sessionRegistry.expires, now));
  await db().delete(actionTokens).where(lt(actionTokens.expires, now));
}
export async function rateLimit(key: string, limit = 10, seconds = 900) {
  const hash = tokenHash(key);
  await pruneExpired().catch(() => {}); // a failed clean-up must never block a sign-in
  const result = await db().execute(
    sql`INSERT INTO rate_limits (key,count,expires) VALUES (${hash},1,now()+${seconds}*interval '1 second') ON CONFLICT (key) DO UPDATE SET count=CASE WHEN rate_limits.expires<now() THEN 1 ELSE rate_limits.count+1 END, expires=CASE WHEN rate_limits.expires<now() THEN now()+${seconds}*interval '1 second' ELSE rate_limits.expires END RETURNING count`,
  );
  return Number(result[0]?.count) <= limit;
}
/** The caller's address as the proxy in front of the app reports it; "" when there is
 * none, as in local development. The last entry is the one our own proxy added. */
export function clientAddress(headers: Headers) {
  return headers.get("x-forwarded-for")?.split(",").pop()?.trim() ?? "";
}
export function failure(
  message: string,
  status = 400,
  code = "request_failed",
) {
  return Response.json(
    { error: { code, message, retryable: status >= 500 } },
    { status },
  );
}
export async function sendEmail(to: string, subject: string, text: string) {
  if (!process.env.RESEND_API_KEY || !process.env.EMAIL_FROM)
    throw new Error("Email delivery is not configured");
  const r = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${process.env.RESEND_API_KEY}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      from: process.env.EMAIL_FROM,
      to: [to],
      subject,
      text,
    }),
    signal: AbortSignal.timeout(10000),
  });
  if (!r.ok) throw new Error("Email delivery failed");
}
// The timeout covers reading the whole response body, so a streamed reply
// (research chat) needs a longer one than an ordinary JSON call.
export async function service(
  userId: string,
  path: string,
  init: RequestInit = {},
  timeoutMs = 30000,
) {
  return fetch(
    `${process.env.RESEARCH_API_URL || "http://127.0.0.1:8000"}/v1/${path}`,
    {
      ...init,
      cache: "no-store",
      headers: {
        ...init.headers,
        "Content-Type": "application/json",
        Authorization: `Bearer ${assertion(userId)}`,
      },
      signal: AbortSignal.timeout(timeoutMs),
    },
  );
}
