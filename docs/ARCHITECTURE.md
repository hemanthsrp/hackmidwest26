# Architecture

How Folio is put together today. The API routes are in [API.md](API.md), the reasons behind the main choices in [DECISIONS.md](DECISIONS.md), and running it on a server in [DEPLOYMENT.md](DEPLOYMENT.md).

## Services

One Docker Compose stack. Only the frontend is reachable from outside (through Caddy on a hosted deploy); everything else talks inside the Compose network.

| Service | Code | Port (internal) | Does |
|---|---|---|---|
| frontend | [`frontend/`](../frontend/README.md) | 3000 | Next.js app: pages, sign-in, and the `/api/*` routes the browser calls. Forwards signed-in requests to research-api with a short-lived signed service assertion |
| research-api | [`microservices/research-api/`](../microservices/research-api/README.md) | 8000 | Assessments, feeds, trending, industries, chat, portfolio, Robinhood, notifications. Runs the decision maker in-process |
| decision-maker | [`microservices/decision-maker/`](../microservices/decision-maker/README.md) | (library) | The rule that sets the label and score, and the explanation around it |
| scraper-analysis | [`microservices/scraper-analysis/`](../microservices/scraper-analysis/README.md) | 8001 | Collects evidence and price signals from the sources, stores them, optional scheduler |
| volatility | [`microservices/volatility-surface-builder/`](../microservices/volatility-surface-builder/README.md) | 8002 | Options-volatility math for live assessments |
| database | pgvector/Postgres 17 | 5432 | Every service's tables; schema owners and order in [DEPLOYMENT.md](DEPLOYMENT.md#database-schema) |
| https, backup | (hosted only) | 80, 443 | Caddy for HTTPS; nightly `pg_dump` |

Also in the repo, not wired into the app: [`jev-tool`](../microservices/jev-tool/README.md) (the shared client every Jev call goes through), [`agentic-search`](../microservices/agentic-search/README.md) (Exa search) and [`yahoo-finance-mcp`](../microservices/yahoo-finance-mcp/README.md) (a market-data MCP server).

```mermaid
flowchart LR
    B[Browser] --> F[frontend]
    F -->|signed service assertion| R[research-api + decision-maker]
    R -->|refresh before a live assessment| S[scraper-analysis]
    R --> V[volatility]
    R --> M[(Postgres)]
    S --> M
    S --> X[Sources: SEC EDGAR + Form 4, news, Senate eFD, House Clerk, Yahoo Finance]
    R -.->|optional| L[Chat model: any OpenAI-compatible endpoint]
    R -.->|optional| R2[Robinhood MCP, read only]
```

## The main flows

**Viewing a page (feed, trending, industries, a stock card, chat context).** research-api's `decide_stored` runs the decision maker on the evidence already stored for that stock, with the options math and any stored Jev judgments, and caches the result for a few minutes. It never triggers ingestion, so a page view does not call any source, and a stock shows the same label on every page. Which stocks are covered is one list: [`coverage.json`](../microservices/research-api/src/research_api/coverage.json).

**A live assessment** (the stock page, signed in). research-api asks scraper-analysis to refresh that symbol (`SCRAPER_API_URL`), then runs the same decision maker plus a model-written explanation. Limited to 10 a minute per user.

**Ingest.** scraper-analysis normalizes and de-duplicates records from the sources, keeps only new ones and stores them in `evidence` and `signals`. It runs on demand (`POST /ingest/run`, `scripts/ingest-local-live.sh`) or on a schedule when `ENABLE_SCHEDULER=true`.

**Chat.** The frontend streams `/v1/chat/stream`. research-api picks the stocks the question is about, attaches their stored assessments and evidence, and calls the configured chat model (`OPENAI_BASE_URL`, `CHAT_MODEL`; locally, Ollama). Each evidence record is sent with its source URL, and `chat_links.py` removes any other URL from the answer before it reaches the user, so an answer can only link to the evidence it was given. A general question that names no stock, sector or coin ("what is an expense ratio?"), when there are no holdings to draw on, goes to the model under separate rules: explain from general knowledge, state no current figures, give no advice. A named stock, sector or coin with no research behind it still gets a fixed "not enough live research" reply. Without a model configured, chat reports that inference is unavailable.

**Robinhood** (off unless `ROBINHOOD_MCP_ENABLED`; always off on a hosted deploy). OAuth with PKCE through Robinhood's own consent screen, then read-only MCP tools for accounts and positions. The token is encrypted per user. Disconnecting deletes the token and the cached portfolio.

## How the label and score are decided

The label and the 0–100 score come from a fixed rule (`combiner-v1` in [`decision_maker/combiner.py`](../microservices/decision-maker/src/decision_maker/combiner.py)), never from a model.

- Four evidence legs each get a direction: news 0.40, insider trades (Form 4) 0.30, price 0.20, congressional trades 0.10.
- At least two legs must be usable, otherwise the result is `insufficient_data` with no score.
- `buy` or `sell` needs the weighted net direction past 0.25 (0.40 when options price high volatility, steep downside skew or an inverted term structure, or the news reports a scheduled event) **and** at least one non-price leg pointing the same way. Otherwise it is `hold`.
- Score = 50 + 50 × net direction. 50 is neutral, not "50% likely".
- People see these as *Evidence leans positive*, *Evidence leans negative* and *Mixed evidence*.

Models only write text around the result: the explanation, chat answers, and (when enabled) ingest tagging and Jev's article judgments and explanation review. The weights and thresholds are hand-set, not fitted to data, and nothing here has been evaluated as a predictor.

## Data and safety boundaries

- Secrets live in `.env` files that are never committed; `.env.example` lists the names.
- Live research (10 a minute), chat (20) and other research-api calls (120) are limited per user, sign-in and account emails per address, and public sample research by one global limit.
- Folio cannot place, change or cancel trades: Robinhood order and account-changing tools are blocked in code.
- Logs rotate at three 10 MB files per service and are not shipped anywhere.
- Account holders can export or delete their data in Settings.

## Known gaps

- The news leg counts only Jev-judged stories (or, with `DECISION_NLP_MODEL`, a local sentiment reader). With Jev off, many stocks rest on insider, price and congressional evidence alone.
- The scheduled coverage is the 10 stocks in `coverage.json`. Chat also answers about any US-listed stock the SEC lists: a ticker named as `$KO` or in capitals is checked against the SEC's list (scraper `GET /symbols/{symbol}`), ingested on demand (at most 2 per question, `ON_DEMAND_INGESTS_PER_HOUR` across users) and answered from what was stored. One ingest took about 19 s on the local stack. For a longer scheduled list, `SCHEDULER_BATCH_SIZE` refreshes only the stalest N symbols per run.
- Chat also quotes what a company reported to the SEC (revenue, profit, operating cash flow, balance sheet, with periods and filing dates), read live from the SEC's XBRL company-facts file through the scraper's `GET /fundamentals/{symbol}` and remembered 6 hours. For an ETF or mutual fund (found through the SEC's fund ticker file and EDGAR's filing search by series) the same endpoint returns the net assets, number of holdings, ten largest holdings, asset mix and country mix from its newest public N-PORT report, which is quarterly and so up to a few months old; chat gets no stock-style label for a fund. Nothing is stored, so there is no screening or ranking across companies or funds yet. Companies based abroad that file with the SEC (ADRs and other 20-F or 40-F filers such as Taiwan Semiconductor, Novo Nordisk, SAP, Toyota and Shell) are read the same way from their annual report, under either the US or the IFRS tag set, and are quoted in the currency they report in (TWD, DKK, EUR, JPY...), named with every figure; nothing converts currency, and their interim (6-K) figures are not read. Not covered: companies listed only on a foreign exchange (no SEC filings, and no free ticker list to join foreign registers to), funds that file no N-PORT (gold and crypto trusts, most money-market funds), fund expense ratio, yield and price, and anything needing a price (P/E, market cap). A company's figures can lag its newest filing (the SEC's file for Prologis stopped at the March 2026 quarter while two later 10-Qs existed); the period is always shown.
- Stocks on other exchanges (`7203.T` Tokyo, `RELIANCE.NS` Mumbai, `SHOP.TO` Toronto, `MC.PA` Paris, `ULVR.L` London...) get a quote page (price, change since the previous close, currency, time of the last trade, market open or closed, refreshed every minute while open), a chart in the stock's own currency, a name search on the Trending page, and chat answers. They come from Yahoo Finance through `yfinance` (`sources/quotes.py`, scraper `GET /quote/{symbol}` and `GET /quote-search`, research-api `GET /v1/quotes/{symbol}` and `/v1/quotes/search`), remembered 30 seconds. The data is unofficial and can be delayed, so every answer says so and none is called real-time; it is a closed test until a licensed source replaces it (see COMPLIANCE.md; `YAHOO_QUOTES_ENABLED=false` turns it off). London pence, South African cents and Israeli agorot are shown in the main currency with the unit named. Chat reads a ticker as foreign only with one of Yahoo's exchange suffixes in capitals or after `$`, and gives no news or research for it: Folio's research covers US-listed stocks.
- A short follow-up that names nothing ("why did it fall this week?", "what does that mean?") is first rewritten
  by one cheap model call using the last four turns ("why did AAPL fall this week?"), and the rewrite picks the
  research and the web search; the model still answers the user's own words. Only a short question after an earlier
  turn costs the extra call, and any failure leaves the question as asked. With nothing earlier to point to, chat
  asks which stock, coin or topic is meant.
- A question that names nothing Folio holds data for ("what did the Fed decide this week?") can be answered from the web. The model first decides whether the question needs the web and, if so, writes a short search query (one cheap call, which also sees the user's last two earlier messages; "NO" for portfolio, general-knowledge and vague follow-up questions; retried once after a rate limit). The scraper's `GET /web-search` asks SearXNG for pages, fetches the top few (connections go only to public addresses, checked and pinned at every redirect; robots.txt honoured for the page and any redirect target; 1.5 MB a page, 20 s for the whole question), reads them with Trafilatura, and hands a page that holds no text without JavaScript to Crawl4AI's headless browser when `CRAWL4AI_URL` is set. Chat answers only from those excerpts, links only those pages, and the code appends a "Web sources" line itself. Limits: 500 searches a day for everyone (`WEB_SEARCHES_PER_DAY`), 10 an hour for each user (`WEB_SEARCHES_PER_USER_HOUR`), results remembered an hour. It is a closed test: it runs only in the local stack (`searxng` always, `crawl4ai` with `--profile browser`, about 8 GB), `SEARXNG_URL` is unset on the hosted stack so it is off there, and COMPLIANCE.md says what must change before a public launch. Not covered: PDFs, pages behind a login, a page whose publisher refuses bots (it is skipped), and Crawl4AI's markdown is cut to its first 2,500 characters, which can be page navigation.
- Chat answers about the 50 largest coins (`BTC`, `ETH`, `SOL`…) from CoinGecko's `coins/markets` (one call for the 250 largest, kept 10 minutes; a copy under an hour old stands in if the provider fails), read through the scraper's `GET /crypto` and `GET /crypto/{symbol}`: price, rank, market cap, 24-hour volume, changes over 1 hour to 1 year, all-time high and supply, each with its as-of time. With `COINGECKO_API_KEY` the paid host is used and the key goes there only, in a header; without it the keyless public API is used (local development only; the hosted stack sets `CRYPTO_REQUIRES_KEY` so crypto is off without a key). A coin is named by its ticker in capitals or after `$` (`CC`, `HYPE`, `LINK`, `NEAR` and `UNI` need the `$`), or by its name in any case (`Stellar`, `Quant`, `Avalanche` and `Canton` need their capital); only the top 50 are found. It is never ingested as a stock, never gets a label, and has no news, history or citation link. CoinGecko requires a visible credit, so the chat page draws "Powered by CoinGecko" from a `sources` field on the stream's final event. The SEC also lists some trusts under coin tickers (BTC, ETH, XRP); chat reads those words as the coin. See COMPLIANCE.md before the app serves other people.
- The ingest scheduler is off by default; with it off, evidence goes stale unless ingested by hand.
- `agentic-search` and `yahoo-finance-mcp` are built but unused.
