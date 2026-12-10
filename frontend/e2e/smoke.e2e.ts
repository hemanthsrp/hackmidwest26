import { expect, test } from "@playwright/test";

// The account-free pages a first-time visitor sees. Without a backend, live
// research requests fail (503) and the pages must still render their content.
const baseURL = "http://127.0.0.1:3200";
const pages = [
  { path: "/", heading: "On your radar" },
  { path: "/stocks/AAPL", heading: "Apple · AAPL" },
  { path: "/trending", heading: "What’s moving. What matters." },
  { path: "/industries", heading: "Every industry has a story." },
  { path: "/login", heading: "Welcome back." },
  { path: "/privacy", heading: "Privacy at Folio" },
  { path: "/terms", heading: null },
];

for (const { path, heading } of pages) {
  test(`${path} renders without a page error`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    // The Content-Security-Policy must not block anything the page needs.
    await page.addInitScript(() =>
      document.addEventListener("securitypolicyviolation", (event) =>
        console.error(`CSP: ${event.violatedDirective} ${event.blockedURI}`),
      ),
    );
    const violations: string[] = [];
    page.on("console", (message) => {
      if (message.text().startsWith("CSP:")) violations.push(message.text());
    });

    // Visitors must never contact another site (fonts, scripts, images).
    const outside: string[] = [];
    page.on("request", (request) => {
      if (!request.url().startsWith(baseURL)) outside.push(request.url());
    });

    const response = await page.goto(path, { waitUntil: "networkidle" });
    expect(outside).toEqual([]);
    expect((await page.request.get("/icon.svg")).status()).toBe(200);

    expect(response?.status()).toBe(200);
    const headers = response!.headers();
    expect(headers["content-security-policy"]).toMatch(/script-src 'self' 'nonce-[^']+'/);
    expect(headers["strict-transport-security"]).toContain("max-age=");
    expect(headers["permissions-policy"]).toContain("camera=()");
    expect(violations).toEqual([]);
    if (heading) await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    else await expect(page.getByRole("heading").first()).toBeVisible();
    expect(errors).toEqual([]);
  });
}
