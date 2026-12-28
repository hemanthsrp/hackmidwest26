# Public beta readiness

Status checked 2026-12-09. Folio runs locally in Docker Compose, and everything a hosted deploy needs is in the repository, but nothing has been deployed: there is no public URL yet. This is not evidence of complete coverage, predictive performance or production reliability.

## Ready in the repository

- **App.** The frontend, its same-origin `/api` routes, signed service assertions and the authenticated Research API. Folio has no order path; Robinhood order and account-changing tools are blocked in code.
- **Honest labels.** The account-free interface labels its examples as illustrative. Live records are labelled separately and never silently replaced with fixtures. Stances read *Evidence leans positive / negative* or *Mixed evidence*, never buy/sell instructions.
- **Local setup.** `scripts/setup-local-beta.sh` creates private local-only secrets and refuses to overwrite `.env`. `compose.frontend.yml` starts Postgres with pgvector, applies every schema in order and waits on health checks. `scripts/ingest-local-live.sh SYMBOL` runs a strict live ingest with no fixture fallback.
- **Limits.** Public stock pages read stored research behind a global limit of 600 requests a minute and never trigger ingestion. Signed-in users are limited per user (live research 10 a minute, chat 20, other calls 120), sign-in and account emails per address.
- **Hosting** ([DEPLOYMENT.md](DEPLOYMENT.md)). Caddy obtains and renews the HTTPS certificate; a nightly `pg_dump` is kept 14 days, and CI restores a backup into an empty database on every change; an uptime check opens a GitHub issue when `/api/health` fails. Logs rotate at three 10 MB files per service.
- **Legal pages.** `/privacy` and `/terms` state the beta data use, the log retention and a contact section that shows `SUPPORT_EMAIL` once it is set.
- **Robinhood.** OAuth with PKCE, encrypted per-user token storage and refresh, a read-tool allow-list, and portfolio snapshots without account numbers or transaction history. Connect, refresh and disconnect were verified end to end with a real account on 2026-12-08 (local stack). Always off on a hosted deploy.

## Required before inviting public users

These need your decisions, accounts or spending:

1. **Host and domain.** Create the server and DNS record, set the production secrets, and switch on deploys (DEPLOYMENT.md). Then repeat the smoke check below against the HTTPS address, restore one real backup on the host, and set `PUBLIC_URL` so uptime alerts run.
2. **Sign-ups.** Decide whether they are open. If yes, configure a verified email sender and test verification, password recovery, OAuth callbacks, session revocation, export, deletion and unsubscribe end to end. Registration defaults to closed.
3. **Legal review and contact.** Have the privacy and terms pages reviewed for the launch jurisdiction and hosting, and set `SUPPORT_EMAIL`.
4. **Sources and license.** [COMPLIANCE.md](COMPLIANCE.md) lists each live source's terms. Yahoo prices, crypto data without a paid CoinGecko key and Seeking Alpha news are not OK for a public site (for crypto: subscribe, set `COINGECKO_API_KEY`, get CoinGecko's written yes that the plan covers a public app, and add its user-agreement and privacy-policy clauses), and the repository is still public. Settle those before the first deploy: the hosted stack now ingests on a schedule from the first start (`ENABLE_SCHEDULER` defaults to true there) and refuses to start without a real `SEC_EDGAR_USER_AGENT` in the host's `.env`.
5. **Robinhood.** Keep it off on the hosted site until Robinhood approves the platform, and complete a security and privacy review before accepting account data.
6. **Inference.** Chat runs on a local Ollama model. The host's provider is Mistral, set with four `.env` values (DEPLOYMENT.md, "Chat provider"); the key, `mistral-embed` (1024 numbers) and `mistral-small-2603` were checked directly against Mistral's API, but the app has not yet run against it. Or set none and launch without chat. Assessments remain current-evidence heuristics with no demonstrated predictive validity.

## Local release-candidate check

```sh
./scripts/setup-local-beta.sh
docker compose -f compose.frontend.yml up --build -d
./scripts/ingest-local-live.sh AAPL
curl --fail http://localhost:3100/api/health
curl --fail http://localhost:8100/health
```

Use the `HOST_PORT` and `RESEARCH_API_PORT` from your `.env` if you changed them. Then walk through the app: a stock page, its sample/live label and source timestamps, and an unavailable provider's explicit error state.

## Checks only a person can do (on the hosted site)

CI covers the sender's request, the provider list and callback addresses, and the account pages in a browser against a real database. It cannot sign in at Google, Apple or Microsoft or send a real email. Before opening sign-ups, do each once on the HTTPS address, with an account you own:

1. **Email.** Create an account with an address you can read. The verification email arrives (check spam), the link opens the login page, and the account then signs in. Then "Forgot password": the email arrives, the new password works and the old one does not.
2. **Each configured provider** (Google, Apple, Microsoft). Its button is enabled on the login page; signing in lands on the dashboard; the provider's console lists exactly `https://<your domain>/api/auth/callback/<google | apple | microsoft-entra-id>` as the redirect address. A provider with no client id in `.env` shows a disabled button.
3. **Sign-in rate limits behind Caddy.** Make a few wrong sign-ins and confirm a different person on another connection is not locked out (the limit is per address, taken from `X-Forwarded-For`).

## What has been verified

- **CI on `main`** (every push): frontend typecheck, unit tests, build, browser smoke test of every public page, account pages in a browser on a real database, and `npm audit`; every Python service's tests; a fresh-database schema check with a backup restore and the sign-up, reset, provider-rule and account-delete tests on that database; all Docker image builds; the deploy stack's config; Python lock and `pip-audit`.
- **Locally on 2026-12-09:** research-api 133 and decision-maker 160 tests, frontend 24 unit tests and 7 browser tests; a backup of the local database (1,861 evidence rows) restored into a fresh Postgres with every table's row count matching.
- **Not verified:** any public URL, the production database, email delivery, a production inference provider, uptime alerts against a real deploy, and source coverage beyond the 10 covered stocks.
