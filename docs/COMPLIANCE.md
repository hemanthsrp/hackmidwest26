# Compliance

What the repository's license, code provenance, data sources and dependencies allow, as checked on 2026-12-10. It records facts and the open decisions; it is not legal advice. The launch checklist in [PUBLIC_BETA_READINESS.md](PUBLIC_BETA_READINESS.md) points here for its source-terms item.

## 1. License of Folio — keep all rights reserved

- The repository has no `LICENSE` file, and no `pyproject.toml` or `package.json` declares one. Legally that means all rights reserved: others may read and fork it on GitHub but have no right to reuse it.
- **Decision (2026-12-10): do not add an open-source license.** Folio is meant to become a public finance app, and MIT or Apache-2.0 would let anyone, a competitor included, copy and sell the code, including how Folio scores and explains things. Add a license only if that is a deliberate choice later.
- **The repository itself is still public**, and anyone can read it today. A missing license does not hide the code. As of 2026-12-10 it has 0 forks and 0 stars, and GitHub's clone traffic shows 22 unique cloners in the last two weeks (that count includes the team and CI, so it does not show how many outsiders copied it). Making it private is the step that actually protects it. That is a separate decision: check first that your GitHub plan still allows the required status checks on a private repo, or `main` loses that protection.
- Several people committed to the repository (see `git shortlog -sne`). Hemanth alone owns the original volatility code (section 2). Who owns the rest, and what the contributors agreed, should be written down before the app is commercial.

## 2. Volatility surface builder provenance — resolved

- `microservices/volatility-surface-builder` was imported on 2026-10-10 in PR #22 from the public repository `hemanthsrp/vol-surface-builder`, at commit `4612f97` ("setup.py updates", 2026-10-10).
- That repository is not a fork and has two commits, both by `hemanthsrp`. The imported code is Hemanth's own work, so there is no third-party license to honor.
- Its README shows an MIT badge, but neither it nor this repository has a license file. Adding one is the same decision as section 1.
- Later changes in this repository were made by Allen Wolf, Andy Chen, Jet Etnyre and Hemanth.

## 3. Data sources and their terms

"Hosted" means a public site that other people use. Most of these sources' own terms are written for personal use, which is what a private local run is. Where a row says *not OK*, the source's own text restricts a public site.

| Source | What Folio uses it for | What the source says | Hosted status | Before launch |
|---|---|---|---|---|
| **SEC EDGAR** (filings, Form 4, ticker lists, XBRL company facts, N-PORT fund reports) | Filing evidence, reported figures, fund holdings | Public. Fair-access rules: at most 10 requests a second, and every client declares a User-Agent with an operator name and contact email ([SEC](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)). | OK | Set `SEC_EDGAR_USER_AGENT` with a real contact in `scraper-analysis.env`. Since this change the adapters refuse to run with the placeholder. Requests are bounded and sequential. |
| **Senate eFD and House Clerk disclosures** | Congressional trades | US law ([5 U.S.C. § 13107(c)](https://www.law.cornell.edu/uscode/text/5/13107)) bars using these reports for unlawful purposes, for any commercial purpose other than news and communications media, to set a credit rating, or to solicit money. The Senate site asks each session to accept this. | OK while Folio stays free and non-commercial | Get legal advice before charging for Folio, running ads or otherwise making money from it. |
| **Yahoo Finance via `yfinance`** (prices, history, options, market signals, commodities, fundamentals) | Stock-page charts, the volatility service, the Yahoo MCP, and quotes for stocks on other exchanges (Tokyo, Mumbai, Toronto, Paris, London...: the quote card on the stock page, the stock search and chat; `sources/quotes.py`) | The `yfinance` README says it is for research and educational use, that the Yahoo API is intended for personal use only, and points to Yahoo's terms. | **Not OK** for a public site | Replace it with a licensed price source or get Yahoo's permission before public launch, or keep the site invite-only. The non-US quotes are a closed test: Folio has no permission from Yahoo, labels every quote "unofficial, may be delayed, not real-time", and `YAHOO_QUOTES_ENABLED=false` on the scraper switches the quote and search routes off (the chart route is separate). The data comes from one file, so a licensed provider replaces it there. |
| **CoinGecko API** (crypto prices, market caps, changes) | Chat answers about the 50 largest coins | A paid plan's terms let you charge for a product that uses the API and show the data in it, but not resell or redistribute API access; they require a visible "Powered by CoinGecko" link (the chat draws it) and a binding user agreement and privacy policy with CoinGecko-specific clauses ([API terms](https://www.coingecko.com/en/api_terms), version of 5 Sept 2025; [attribution guide](https://brand.coingecko.com/resources/attribution-guide)). The keyless public API and the free Demo plan are for trying things out; the Demo plan needs attribution and has no commercial licence. Basic ($29 a month billed yearly, 100,000 credits, 300 calls a minute) lists a "Commercial license" but its card is headed "For personal use cases". | **Not OK** until a paid key is set and CoinGecko confirms in writing that Basic covers showing prices to the users of a public app; fine on your own machine without a key | Subscribe, put `COINGECKO_API_KEY` in `scraper-analysis.env`, get that confirmation (or take Analyst, $103 a month yearly, same code), and add the user-agreement and privacy-policy clauses before launch. The hosted stack sets `CRYPTO_REQUIRES_KEY`, so without a key crypto is off rather than unlicensed. Checked and not chosen: CoinPaprika (Starter to Ultimate are "commercial use inside your company"; showing data to your own customers is Enterprise, by contract), Coinbase's public data (bars building an application for others), CoinMarketCap (commercial use starts at $79 a month; no all-time high or 1-year change in its list call). |
| **Yahoo Finance RSS** | News headlines and summaries | The feed is marked as Yahoo's copyright. | Risky | Same as above. |
| **Seeking Alpha RSS** | News headlines and summaries | The feed limits use to personal, non-commercial use and prohibits publishing it for public or commercial use. | **Not OK** for a public site | Remove it from the feed list, or never show its items to users. There is no switch for a single feed today, so this is a code change. |
| **CNBC and MarketWatch RSS** | News headlines and summaries | MarketWatch's feed is marked as Dow Jones's copyright. CNBC's feed states no terms. I did not find either publisher's feed terms. | Unverified | Show the headline, source name and link only, and read each publisher's terms. |
| **Marketaux API** (optional, needs a key) | News | The pricing page shows a free plan of 25 requests a day. I found no usage or redistribution terms on it. | Unverified | Read the terms when you sign up and check the plan allows a public site. |
| **Reddit public listings** | Social posts | Reads Reddit's public JSON listings, not its API. The code records the terms and ban risk as accepted. | Keep off | Off by default and forced off in both Compose stacks. Do not turn it on for a host. |
| **USDA drought and NOAA climate data** | Commodity context | US government data. NOAA's data service needs a free token. | Not individually reviewed | Read NOAA's terms when you set the token. |
| **Robinhood MCP** | Read-only portfolio | Separate approval from Robinhood. | Off on hosted | See the Robinhood item in PUBLIC_BETA_READINESS.md. |
| **Chat and embedding models** | Chat answers, search | Local Ollama today. The host's provider is Mistral. | Terms read, not accepted | Mistral's commercial terms (effective 2026-09-25, section 4.2) say it does not train on customer data or outputs except where you opt in, give feedback, or use Labs or preview models. Create the account and accept the terms yourself. The privacy page covers a hosted model provider in general terms; the legal review should confirm that is enough. |
| **FinBERT** (`DECISION_NLP_MODEL`, optional) | Reads news sentiment | The research-api README states its weights are non-commercial (CC BY-NC-SA 4.0). | Off by default | Leave unset on any commercial or public host. |

What Folio shows from each news item is the title, a summary, the source name, a link and a date (`evidence[]` in [API.md](API.md)). Showing only the headline, the source and the link is the safest form of that.

## 4. Dependency licenses

Scanned 2026-12-10.

- **Frontend (production packages in `package-lock.json`):** mostly MIT, ISC, Apache-2.0 and BSD. Two exceptions: the `sharp` image libraries that Next.js pulls in (LGPL-3.0-or-later, shipped unmodified) and `caniuse-lite` (CC-BY-4.0, which wants attribution).
- **Python (the built service images):** mostly MIT, BSD and Apache-2.0. `psycopg` and `psycopg-binary` are LGPL-3.0 and `certifi` is MPL-2.0, both used unmodified. `peewee` publishes no license metadata; its repository is MIT. Folio's own packages declare none (section 1).
- **No GPL or AGPL package was found** in either scan.
- **Fonts:** DM Sans and Manrope are open fonts under the SIL Open Font License, and are served from this site.

## 5. Open decisions

1. Whether to make the repository private, and a written agreement on who owns what with the other authors (section 1).
2. A licensed price source in place of Yahoo, and a paid CoinGecko key (with CoinGecko's written confirmation that the plan covers a public app) for crypto, before any public launch (section 3).
3. Whether to turn off Seeking Alpha, and whether to show only headline, source and link for news (section 3).
4. Whether Folio will ever make money, which changes the congressional-data answer (section 3).
