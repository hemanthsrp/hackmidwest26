import { defineConfig, devices } from "@playwright/test";

// Browser tests of the account pages against a real, migrated database. They need
// TEST_DATABASE_URL (a disposable Postgres) and a built app (`npm run build`); without
// the database they skip. A small stand-in for the research API runs inside the test.
// Run: `npm run test:e2e:db`.
const port = 3201;
export const researchApiPort = 3202;

export default defineConfig({
  testDir: "e2e-db",
  testMatch: "**/*.e2e.ts",
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.TEST_DATABASE_URL
    ? {
        command: `npx next start -p ${port} -H 127.0.0.1`,
        url: `http://127.0.0.1:${port}/login`,
        reuseExistingServer: !process.env.CI,
        timeout: 60_000,
        env: {
          AUTH_SECRET: "e2e-only-secret-not-used-anywhere-else",
          AUTH_URL: `http://127.0.0.1:${port}`,
          AUTH_TRUST_HOST: "true",
          DATABASE_URL: process.env.TEST_DATABASE_URL,
          RESEARCH_API_URL: `http://127.0.0.1:${researchApiPort}`,
          SERVICE_ASSERTION_SECRET: "e2e-service-secret-with-at-least-32-characters",
        },
      }
    : undefined,
});
