# CI/CD

Three GitHub Actions workflows. Nothing is provisioned by them: deploying needs a host you set up yourself, and stays off until you turn it on.

| Workflow | Runs on | Does |
|---|---|---|
| [`ci.yml`](../.github/workflows/ci.yml) | every push and pull request | Frontend typecheck, tests, build and `npm audit`; each Python service's tests as its own job; a build of all five Docker images (not pushed); a check of `compose.deploy.yml`; a backup-and-restore of a fresh database |
| [`cd.yml`](../.github/workflows/cd.yml) | CI passing on a push to `main`; or by hand | **Publish:** push the five images to GitHub Container Registry as `ghcr.io/hemanthsrp/hackmidwest26/<image>:<commit sha>` and `:main`. **Deploy** (only when switched on): roll that SHA out to one Docker host over SSH, then check `/api/health` |
| [`uptime.yml`](../.github/workflows/uptime.yml) | every 10 minutes, once deploys are on and `PUBLIC_URL` is set | Calls `PUBLIC_URL/api/health`. After two failures 30 seconds apart it opens one issue labelled `uptime`, so GitHub notifies you; when the check passes again it closes that issue. Scheduled runs can start late, and GitHub pauses them after 60 days without repository activity |

Images: `frontend`, `frontend-migrator`, `research-api`, `scraper-analysis`, `volatility-surface-builder` (internal-only; supplies the options-volatility input to live assessments).

## Turning on deploys

Any one Docker host works; the hackathon's hosting study ([archive/AKAMAI_FEASIBILITY.md](archive/AKAMAI_FEASIBILITY.md)) settled on one `g6-standard-1` Linode with a Cloud Firewall running Docker Compose. Creating it costs money, so it is your call. Once a host exists:

**On the host** (once)

1. Install Docker Engine with the Compose plugin; create a deploy user in the `docker` group that can log in with an SSH key.
2. Create the deploy folder (default `/opt/folio`, owned by that user) and put a `.env` there, mode `600`, with at least:

   ```sh
   POSTGRES_PASSWORD=...           # a long random value
   AUTH_SECRET=...                 # 32+ random bytes
   SERVICE_ASSERTION_SECRET=...    # 32+ random bytes, different from AUTH_SECRET
   AUTH_URL=https://your.domain    # the public HTTPS address
   DOMAIN=your.domain              # the same host name, for the HTTPS certificate
   SEC_EDGAR_USER_AGENT="Folio you@your.domain"  # operator name and a real contact email; SEC asks for it
   HOST_PORT=3100                  # loopback port for the deploy's health check
   ```

   Optional: `BACKUP_KEEP_DAYS` (default 14), `SUPPORT_EMAIL`, `BROKER_ENCRYPTION_KEY`, `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `CHAT_MODEL` / `EMBEDDING_MODEL` (all four or none, see Chat provider below), `RESEND_API_KEY` / `EMAIL_FROM` / `DIGEST_JOB_SECRET`, `ALLOW_REGISTRATION`, `DECISION_NLP_MODEL`, `ENABLE_SCHEDULER` (on by default here, so stocks stay fresh; set `false` only to stop all automatic ingest), `SCHEDULER_SYMBOLS`, `SCHEDULER_INTERVAL_MINUTES`, `SCHEDULER_OFFHOURS_FACTOR`. Scraper keys go in `scraper-analysis.env` in the same folder, including `COINGECKO_API_KEY` for crypto answers (without it the hosted stack turns crypto off). Every name is listed in [`compose.deploy.yml`](../compose.deploy.yml) and the [`compose.base.yml`](../compose.base.yml) it extends (the deploy copies both to the host); secrets never live in the repository.
3. Point the domain's DNS (an `A` record, plus `AAAA` for IPv6) at the host, and allow only ports 22, 80 and 443 in the host's firewall (on Linode, a Cloud Firewall). The stack's `https` service (Caddy) gets and renews the Let's Encrypt certificate for `DOMAIN` by itself and forwards to the frontend; Postgres and the internal APIs are reachable only inside the Compose network.

**On GitHub** (Settings)

| Where | Name | Value |
|---|---|---|
| Environments | `production` | Add yourself as a required reviewer, so each deploy waits for your approval |
| Secrets (production environment) | `DEPLOY_HOST` | Host name or IP |
| | `DEPLOY_USER` | The deploy user |
| | `DEPLOY_SSH_KEY` | That user's private key (a key used only for deploys) |
| | `DEPLOY_KNOWN_HOSTS` | Output of `ssh-keyscan <host>`, checked against the host's real fingerprint; the job refuses unknown host keys |
| Variables | `DEPLOY_ENABLED` | `true` to switch deploys on; anything else keeps them off |
| | `DEPLOY_PATH` | Optional, default `/opt/folio` |
| | `PUBLIC_URL` | The public address, e.g. `https://your.domain`. Shown on the deployment and checked by `uptime.yml`; set it to get downtime alerts |

The deploy logs the host in to the registry with the run's short-lived token and logs out after pulling, so no registry credential is stored on the host.

## Chat provider

Chat answers and semantic search need an OpenAI-compatible provider. Set all four in the host's `.env`, or none to launch without them (the explanation is then a labeled template, and chat is not given the stored records closest in meaning to the question). The scraper gets the same four values, so it embeds stored articles with the same model the research API searches with. Do not put separate `AKAMAI_*` values in `scraper-analysis.env` for this: the stack's own values replace them.

The chosen provider is Mistral. Its REST API takes `input` and returns `data[0].embedding`, the shape the code already expects, and `mistral-embed` returns 1024-dimensional vectors, which the database column requires. Mistral's commercial terms say it does not use customer data or outputs to train its models except in listed cases such as opt-in or feedback; read them for your account.

```sh
OPENAI_BASE_URL=https://api.mistral.ai/v1
OPENAI_API_KEY=...                  # a Mistral API key, created in your own account
CHAT_MODEL=mistral-small-2603       # a dated name stays the same; "-latest" names can change. List yours: GET /v1/models
EMBEDDING_MODEL=mistral-embed
```

Chat questions go to the provider. The privacy page already covers a hosted model provider in general terms ("Research assistant and service providers"); have the legal review in PUBLIC_BETA_READINESS.md confirm it is specific enough. If you change the embedding model later, the articles already stored keep their old vectors and search will not match them until they are embedded again; on a fresh host there is nothing to redo. Checked directly against Mistral's API with a real key: `mistral-embed` returned 1024 numbers and `mistral-small-2603` answered a chat request. The app itself has not yet run against Mistral, so send one chat message and one stock question on the host and read the `research-api` and `scraper-analysis` logs.

## A deploy

1. A merge to `main` runs CI. When it passes, CD publishes the images for that exact commit.
2. The deploy job waits for approval in the `production` environment.
3. On the host it pulls the images for that SHA, runs `docker compose up -d --wait` (migrations and the scraper schema run first, as in local Compose), records the SHA in `DEPLOYED_TAG` and calls `/api/health`. A service that does not become healthy within 5 minutes fails the job.

Deploys run one at a time, in order. The Postgres data lives in the `folio-data` volume and survives redeploys.

## Backups and restore

The stack's `backup` service writes one `pg_dump` file a night at 03:00 UTC to `backups/folio-<UTC time>.dump` in the deploy folder, and deletes files older than `BACKUP_KEEP_DAYS` (default 14). It logs `backup written: …` or `backup FAILED`:

```sh
docker compose -f compose.deploy.yml logs backup
```

Those files sit on the same disk as the database, so copy them off the host too, for example by turning on your provider's host backups (Linode Backups) or by pulling them to another machine:

```sh
rsync -a deploy@your.host:/opt/folio/backups/ ~/folio-backups/
```

CI's *Database schema on a fresh database* job takes a backup the same way, restores it into an empty database and checks every table's row count matches.

**Restore** (on the host, in the deploy folder). This replaces the live database with the backup; everything written since that backup is lost.

```sh
export IMAGE_TAG=$(cat DEPLOYED_TAG)
docker compose -f compose.deploy.yml stop https frontend research-api scraper-analysis backup
docker compose -f compose.deploy.yml exec -T database dropdb -U folio folio
docker compose -f compose.deploy.yml exec -T database createdb -U folio folio
docker compose -f compose.deploy.yml exec -T database pg_restore -U folio --dbname=folio --no-owner --exit-on-error < backups/folio-<UTC time>.dump
docker compose -f compose.deploy.yml up -d --wait
```

## Database schema

One Postgres holds every service's tables. Three owners create them, in this order on every start (Compose waits for each):

| Order | Owner | Creates | How |
|---|---|---|---|
| 1 | frontend (`frontend-migrations`) | accounts, sessions, tokens, rate limits | Drizzle migrations in `frontend/drizzle` |
| 2 | scraper (`scraper-schema`) | `evidence`, `signals`, `volatility_snapshots` | `scraper_analysis.storage.bootstrap` (`schema.sql`) |
| 3 | research-api (on start) | `research_user_records` | `research_api.storage` |

Every step is safe to repeat, so a redeploy re-runs all three. The owners never touch each other's tables. CI's *Database schema on a fresh database* job applies all three twice to an empty database and stores one record of every kind. A database with evidence stored before the lifecycle columns existed can be backfilled once with `microservices/scraper-analysis/storage/lifecycle_schema.sql`; a new one needs nothing.

## Rolling back

Actions → CD → Run workflow on `main`, with **image_tag** set to an earlier commit SHA (for example the one in `DEPLOYED_TAG` before the bad deploy). It skips publishing and deploys that tag. Database migrations are not reversed: a rollback across a schema change needs a manual decision.

## Not covered yet

- Backups stay on the host until you copy them off (see *Backups and restore*).
- No log shipping; each service keeps at most three 10 MB log files.
- Robinhood linking stays off on hosted deployments until the platform approval in [PUBLIC_BETA_READINESS.md](PUBLIC_BETA_READINESS.md).
