# Decisions

Choices that shape how Folio works, with the reason for each. Add an entry when a choice is made; do not rewrite earlier ones silently. The hackathon-era planning (team lanes, the Gate 0 open questions, the proposed MVP) is in [archive/DECISIONS_HACKATHON.md](archive/DECISIONS_HACKATHON.md).

## Decisions since the hackathon

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-11-17 | Local chat and embeddings run on Ollama through the OpenAI-compatible settings (`OPENAI_BASE_URL`, `CHAT_MODEL`, `EMBEDDING_MODEL`) | The hackathon inference endpoint stopped responding | Local `.env` only; no code change |
| 2026-11-17 | Live assessments refresh the symbol through scraper-analysis first; the volatility service supplies the options math | Assessments were reading stale evidence and skipping the options input | PR #56, #58 |
| 2026-11-18 | One assessment engine (`decide_stored`) for feeds, lists, chat and the stock page | Pages used a separate averaging rule, so one stock could show different labels | PR #60 |
| 2026-11-18 | Covered stocks are defined once, in `coverage.json` | The list was copied in five places and drifted | PR #61 |
| 2026-11-18 | Python 3.12 everywhere, dependencies locked in `requirements/requirements.txt` (named `python.lock` until #92), `pip-audit` and Dependabot in CI, base images pinned by digest | Two builds of one commit could differ | PR #62, #68 |
| 2026-11-18 | One `compose.base.yml` shared by the local and hosted stacks; three schema owners in a fixed order, tested on a fresh database in CI | The stacks had drifted apart, which caused two production-only bugs | PR #77, #78 |
| 2026-12-09 | People see *Evidence leans positive / negative* and *Mixed evidence*, not Buy / Sell / Hold; internal values unchanged | Describe the evidence, never instruct a trade | PR #83 |
| 2026-12-09 | Per-user limits: live research 10 a minute, other research-api calls 120 a minute | One account could make unlimited expensive calls | PR #84 |
| 2026-12-09 | Logs rotate (3 × 10 MB per service) and the privacy page states it; `SUPPORT_EMAIL` is the public contact | Retention and a contact must be published before sign-up opens | PR #85 |
| 2026-12-09 | Robinhood is always off on a hosted deploy until Robinhood approves the hosted platform; verified end to end locally | Required by Robinhood; a host `.env` must not turn it on | PR #85, #86 |
| 2026-12-09 | Hosting: Caddy for HTTPS, nightly `pg_dump` kept 14 days with a restore tested in CI, uptime alerts as GitHub issues; images stay private on GHCR | No new accounts or third-party images needed | PR #87 |
| 2026-12-09 | Every page sends a Content-Security-Policy with a fresh nonce per request, plus HSTS and Permissions-Policy; all pages render per request. The policy allows no other site. `style=""` attributes are allowed (`style-src-attr`), and `next dev` also gets `unsafe-inline` styles because it injects CSS without a nonce | Stops injected scripts and framing; a nonce only works on pages rendered per request. The browser smoke test now fails on any blocked resource or any request to another site | `frontend/src/proxy.ts`, `next.config.ts` |
| 2026-12-10 | Fonts (DM Sans, Manrope) are self-hosted through `next/font`, which downloads them once at build time; the app has a site icon | Loading them from Google sent every visitor's IP address to Google, and the missing icon logged a 404 on every page | `frontend/src/app/layout.tsx`, `frontend/src/app/icon.svg` |
| 2026-12-10 | Compliance record in `docs/COMPLIANCE.md`: Folio stays all rights reserved, with no open-source license (the app is meant to become a public product); volatility code provenance confirmed as Hemanth's own; SEC and congressional adapters refuse to run with the placeholder contact | A public repo with no license is all rights reserved, and SEC asks clients to declare a real contact | `docs/COMPLIANCE.md`, `sources/base.py` |
| 2026-12-09 | Stay on the exact `next-auth@5.0.0-beta.32` pin for now; moving to Better Auth is evaluated in issue #99 | v5 is the newest build and v4 would mean rewriting working code. Auth.js has joined Better Auth, so a later move is likely. A migration is too large to mix into other work | Issue #99 |

## Recorded Gate 0 decision — assessment score semantics (2026-10-11)

**Decision:** Accept `assessment.score` as an optional display value for `live` and `sample_decision` responses only. It is an integer computed as `round(50 + 50 * net_direction)`, bounded to 0–100. `net_direction` is the decision-maker's hand-set weighted heuristic over usable evidence legs; **50 means neutral**, not “50% likely.” The label remains the primary conclusion.

- `assessment.score` is `null` when `assessment.label` is `insufficient_data`; fixture-only `sample` mode omits a numeric score.
- `assessment.score_sell_at_or_below` and `assessment.score_buy_at_or_above` expose the label-transition points for the current combiner rule. They are rule metadata, not calibrated confidence thresholds.
- The UI must call it **“Heuristic score”** and present it beside the categorical label, horizon, provenance/data mode, and uncertainty. It must not describe the value as a probability, forecast, expected return, validated predictor, personalized recommendation, or trade signal.
- The value may support explainability and demo comparison, but it does not independently trigger an action. Any change to the formula, weights, label thresholds, or UI wording requires a decision-record update and regression coverage.

**Owner / participants:** Jet; contract must remain consumable by Cai/Hemanth/Allen.

**Why / evidence:** PR #26 implements and tests the same 0–100 rescale in the decision maker and Research API. Recording its exact meaning prevents the frontend from treating a hand-set directional scale as confidence or performance evidence.

**Impact:** `docs/API.md`, `docs/archive/api-contract-v0.md`, decision-maker response models, and Research API response assembly must preserve these semantics. Provider rights, live-data behavior, score evaluation/backtesting, and broader v0 contract approval remain separate Gate 0 items.


## Recorded decision — local NLP reader in the news leg (2026-11-16)

**Decision:** An optional local sentiment model (`decision-maker/nlp.py`, switched on by `DECISION_NLP_MODEL`, off by default) reads news that Jev did not judge, so those records can count in the news leg at `credibility x 0.35 x reading confidence`. A record is read only when its headline names the company and no other known company, and is not a market wrap-up. A reading never changes a Jev-judged record's weight; on those records it is only compared (`nlp_cross_check`). A news leg with fewer than 3 Jev-judged stories (`backs_label: false`) can move the net direction but cannot create a label: it does not count toward the two usable legs, and cannot be the evidence leg that agrees with a buy or sell. The news leg also reports `agreement`, `coverage` and `confidence`; the combiner does not read them.

**Owner / participants:** proposed and approved by Hemanth on 2026-11-16, using his project-wide override of lane approvals (the decision-maker lane is Jet's).

**Why / evidence:** With Jev off or unavailable, unjudged news is left out of the news leg entirely. On `jev-tool/evals/article_quiz.json`, `ProsusAI/finbert` behind the headline rule gave 20 usable readings on 30 on-topic items, 19 with the right direction, and none on the 8 off-topic items (Jev: 30/30). That is a 38-item sanity check, not an evaluation. On the local live store (AAPL, NVDA, TSLA, MSFT, Yahoo Finance news ingested 2026-11-16, no Jev judgments), the first version flipped three labels on NLP-only news with a news confidence of about 0.06 (AAPL hold to buy, NVDA hold to sell, TSLA `insufficient_data` to hold) and counted headlines about other companies or the whole market. The `backs_label` rule and the other-company and market-wide filters were added for that; with them all four labels match the run without the reader.

**Alternatives and tradeoffs:** Using the reading to re-weight Jev-judged records was rejected, because FinBERT was wrong on 7 items where Jev was right, so it would only have pulled correct readings down. An LLM reader (TradingAgents, FinGPT) costs a call per article and is not deterministic. FinBERT's weights are CC BY-NC-SA 4.0 (non-commercial); the model id is configurable for that reason.

**Impact:** With the variable unset, labels and scores are unchanged (the existing tests are untouched). With it set, the news leg can become usable from NLP-only stories and move the net direction and score, but a label only changes when at least two other legs (or 3 Jev-judged news stories) already back it. `meta.decision_trace.legs[news].inputs` and `meta.nlp_readings` gain fields; no response field changes.

**Follow-up:** an evaluation on more than the quiz set before enabling it by default, and a run with Jev on, which the live store run could not include (no TypeSafe key locally).

## Recorded decision — explicit stages for six flows (2026-11-17)

**Decision:** Six flows whose stages were tracked by loose flags now have one named stage each and one place that changes it.

- **Article judgment and grading:** a grade records the judgment it was built from (`judged_by`). The decision maker ignores a grade from an earlier stage, so an article judged off-topic at decision time no longer counts in the news leg because of a `source_only` grade stored while Jev was unavailable.
- **Account:** pending verification → active (`frontend/src/lib/account.ts`). The sign-up password travels on the verify link (`action_tokens.password_hash`, migration `0001`) and is applied only when that link is opened, and a reset link also activates the account.
- **Robinhood connection:** disconnected → authorizing → connected (`broker.connection_state`). Connecting and disconnecting are one transaction, and leaving `connected` clears the cached portfolio.
- **Email outbox:** pending → sending → delivered, sending → pending, and pending → cancelled (`notifications.OUTBOX_TRANSITIONS`). Turning email alerts off cancels queued email, and a claim older than 15 minutes returns to the queue. `/v1/notification-preferences` now reads and writes the same alert keys as `/v1/me/preferences` (issue #48).
- **Evidence lifecycle:** fresh → stale → archived, worked out when a record is read and only ever moving forward (`scraper_analysis/pipeline/lifecycle.py`, ported in `decision_maker.models.current_lifecycle`). A re-ingest can no longer un-archive a row.
- **Scheduler:** each symbol reports one `outcome`. This is additive; `ok`, `partial` and `error` are unchanged.

**Owner / participants:** approved by Hemanth on 2026-11-17 under his project-wide override of lane approvals (decision-maker and research-api are Jet's lane, scraper-analysis is Cai's).

**Why / evidence:** Each change has a test that shows the combination that used to be possible. Against a throwaway Postgres database, the original sign-up flow left a verified account with the first registrant's password (`attacker_password_works=true`). The original upsert turned an archived row back to `fresh` with `archived_at` cleared.

**Not changed:** `/v1`'s own freshness cutoffs (24 hours for news, 3 days for a market close) and the decision maker's `stale_after_seconds` still decide what is used; `lifecycle_status` is now accurate but those readers do not consult it. On a weekend a signal can be labelled `stale` while `/v1` still treats the close as current.

**Follow-up:** run migration `0001` before deploying the frontend; decide whether `/v1` and the decision maker should read `lifecycle_status` instead of their own cutoffs.

## Decision log template

Add entries only after agreement; don't rewrite prior choices silently.

```text
Date:
Decision:
Owner / participants:
Why / evidence:
Alternatives and tradeoffs:
Impact on API, tasks, demo and deployment:
Follow-up and reviewer:
```
