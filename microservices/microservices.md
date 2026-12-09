# Microservices

| Service | State |
|---|---|
| [Research API](research-api/README.md) | Everything the frontend calls: assessments, feeds, chat, portfolio, Robinhood, notifications |
| [Decision maker](decision-maker/README.md) | The `combiner-v1` rule that sets the label and score, and the explanation around it; runs inside research-api |
| [Scraper analysis](scraper-analysis/README.md) | Evidence collection, signals, divergence, briefing, optional scheduler and Jev judgment. See its [integration guide](scraper-analysis/INTEGRATION.md) |
| [Jev tool](jev-tool/README.md) | Shared Jev/MCP package; all Jev calls go through it |
| [Volatility surface builder](volatility-surface-builder/README.md) | Options-volatility math for live assessments, through `VOL_SURFACE_URL` |
| [Yahoo Finance MCP](yahoo-finance-mcp/README.md) | Fixture-first market-data MCP server; not wired into the pipeline |
| [Agentic search](agentic-search/README.md) | Fixture-first Exa search boundary; not wired into the pipeline |

How they fit together: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
