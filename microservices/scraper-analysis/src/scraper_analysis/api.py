import math
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from xml.etree import ElementTree

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from .agents import synthesis_agent
from .config import get_settings
from .pipeline import divergence
from .pipeline.ingest import IngestPartialFailure, IngestResult, InvalidSymbolError, ingest_symbol, validate_symbol
from .scheduler import Scheduler, build_owner_lock
from .sources import price_history
from .sources import crypto, quotes, sec_facts, sec_funds, sec_tickers, web
from .sources.sec_edgar import _pace
from .sources.base import SourceUnavailableError, declared_user_agent, sanitize_error
from .storage.store import get_store

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.scheduler = None
    if settings.enable_scheduler:
        scheduler = Scheduler(
            # Scheduler normalizes, validates and de-duplicates these.
            symbols=[s for s in settings.scheduler_symbols.split(",") if s.strip()],
            interval_minutes=settings.scheduler_interval_minutes,
            offhours_factor=settings.scheduler_offhours_factor,
            tag=settings.scheduler_tag,
            batch_size=settings.scheduler_batch_size,
            # With DATABASE_URL set: a per-run factory of Postgres advisory
            # locks (own connection per run) so only one process/replica can
            # own the scheduler. None = in-process only.
            owner_lock=build_owner_lock(settings),
        )
        # start() refuses (start_error in /scheduler/status) if another
        # scheduler run owns this process (incl. one still stopping/draining), or
        # another process holds the advisory lock; it never runs two at once.
        scheduler.start()
        app.state.scheduler = scheduler
    try:
        yield
    finally:
        if app.state.scheduler is not None:
            await app.state.scheduler.stop()


app = FastAPI(title="scraper-analysis", version="0.1.0", lifespan=lifespan)


@app.get("/scheduler/status")
def scheduler_status() -> dict:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is None:
        return {"enabled": False}
    return scheduler.status()


@app.post("/briefing")
def briefing(symbol: str = Query(..., description="Ticker symbol, e.g. AAPL")) -> JSONResponse:
    """Cited research briefing from the stored evidence (Strands synthesis
    agent). Costs a Bedrock call, hence POST. Never a buy/sell call."""
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        return JSONResponse(synthesis_agent.generate_briefing(validated))
    except synthesis_agent.BriefingUnavailableError as exc:
        # Same envelope shape as docs/archive/api-contract-v0.md errors.
        return JSONResponse(
            status_code=503,
            content={
                "error": {"code": "briefing_unavailable", "message": sanitize_error(exc), "retryable": True}
            },
        )


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/ingest/run", response_model=None)
def ingest_run(
    symbol: str = Query(..., description="Ticker symbol, e.g. AAPL"),
    live: bool = Query(True, description="Try live sources; false forces fixtures"),
    fallback: bool = Query(
        True,
        description="When a live source fails, substitute its labeled fixture. "
        "Pass false to refuse fixtures: failed sources are omitted and reported as 'unavailable'.",
    ),
    tag: bool = Query(True, description="Run the Strands/Bedrock tagging agent on each record"),
    judge: bool = Query(
        True,
        description="Add a Jev judgment (details.jev) to new news/social records. No-op unless JEV_ENABLED.",
    ),
):
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from .pipeline import jev_judge

    partial_error = None
    with jev_judge.for_request(judge):
        try:
            result = ingest_symbol(validated, allow_live=live, tag=tag, fallback=fallback)
        except IngestPartialFailure as exc:
            # The evidence is already stored; a bare 500 would claim otherwise.
            result = IngestResult(exc.evidence, [], exc.reports)
            partial_error = sanitize_error(str(exc))
    # Adapters already sanitize via sources.base.resolve(); repeat it at the
    # API boundary so no future source path can return raw upstream text.
    sources = [
        {**asdict(s), "error": sanitize_error(s.error) if s.error else None} for s in result.sources
    ]

    # Strict mode with nothing live: this is the contract's provider_unavailable
    # case, not an empty success.
    if live and not fallback and not result.any_live:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "provider_unavailable",
                    "message": "No live source was reachable; no evidence was collected and fixtures were refused.",
                    "retryable": True,
                    "details": {"sources": sources},
                }
            },
        )

    return {
        "symbol": validated,
        "count": len(result.evidence),
        "evidence": [e.model_dump(mode="json") for e in result.evidence],
        "signals": [s.model_dump(mode="json") for s in result.signals],
        "sources": sources,
        "warnings": ([f"signals step failed after the evidence was saved: {partial_error}"] if partial_error else []) + [
            f"{s['name']}: live source failed, "
            + ("fixtures substituted" if s["status"] == "fallback" else "omitted (fixtures refused)")
            + f" ({s['error']})"
            for s in sources
            if s["status"] in ("fallback", "unavailable")
        ]
        + [
            # Live but incomplete (e.g. some House PTR PDFs unreadable): the
            # data is real, but coverage is partial and must not look complete.
            f"{s['name']}: live source returned partial coverage ({s['error']})"
            for s in sources
            if s["status"] == "live" and s["error"]
        ],
    }


def _json_safe(value):
    """Replace non-finite floats (NaN, +-inf) with None, recursively. Stored rows written
    by older code may hold them, and strict JSON cannot encode them: without this one
    legacy value turns the whole response into a 500."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


@app.get("/evidence")
def get_evidence(
    symbol: str = Query(...),
    ranked: bool = Query(
        False,
        description="Sort by graded strength (freshness applied) and add strength_now plus a news_tone summary. "
        "Only meaningful for records graded with JEV_ENABLED.",
    ),
    relevant_only: bool = Query(False, description="Leave out records graded off-topic or unusable for the symbol."),
) -> dict:
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    items = get_store().query_evidence(validated)
    if ranked or relevant_only:
        # Opt-in views over the stored grade; the default response below is unchanged.
        from .pipeline import grade

        shown = [e for e in items if not grade.is_gated(e)] if relevant_only else items
        if ranked:
            shown = grade.rank(shown)
        return _json_safe({
            "symbol": validated,
            "status": "ok" if shown else "insufficient_data",
            "evidence": [
                {**e.model_dump(mode="json"), "strength_now": grade.current_strength(e)} for e in shown
            ],
            "hidden_as_off_topic": len(items) - len(shown),
            "news_tone": grade.news_tone(items),
        })
    return _json_safe({
        "symbol": validated,
        "status": "ok" if items else "insufficient_data",
        "evidence": [e.model_dump(mode="json") for e in items],
    })


@app.get("/symbols/{symbol}")
def get_symbol(symbol: str) -> dict:
    """Whether the SEC lists this ticker (a company, or an ETF or mutual fund), with the company's name:
    how callers tell a real US-listed security from a word that only looks like a ticker."""
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError:
        return {"symbol": symbol.strip().upper()[:12], "listed": False, "name": None, "kind": None}
    try:
        with httpx.Client(headers={"User-Agent": declared_user_agent()}, timeout=10.0) as client:
            info = sec_tickers.lookup(validated, client)
            # The fund file is only read on a miss, so an outage there cannot break a stock lookup.
            fund = None if info else sec_funds.lookup(validated, client)
    except (httpx.HTTPError, ValueError, SourceUnavailableError) as exc:
        raise HTTPException(status_code=503, detail="SEC ticker list unavailable") from exc
    return {"symbol": validated, "listed": bool(info or fund), "name": info.title if info else None,
            "kind": "stock" if info else "fund" if fund else None}


def _crypto_client() -> httpx.Client:
    # No contact address here: the SEC's declared user agent is for the SEC only.
    return httpx.Client(headers={"User-Agent": "folio-research"}, timeout=15.0)


@app.get("/crypto")
def get_crypto_coins() -> dict:
    """Name and ticker of the 50 largest coins, so callers can tell which words in a question name one."""
    try:
        with _crypto_client() as client:
            return {"coins": crypto.top(client)}
    except (httpx.HTTPError, ValueError, SourceUnavailableError) as exc:
        raise HTTPException(status_code=503, detail="Crypto data unavailable") from exc


@app.get("/crypto/{symbol}")
def get_crypto(symbol: str) -> dict:
    """Live market figures for one coin, in the same shape as /fundamentals."""
    if not crypto.SYMBOL.fullmatch(symbol):
        return crypto.build(symbol[:12], None)
    try:
        with _crypto_client() as client:
            return crypto.fetch(symbol, client)
    except (httpx.HTTPError, ValueError, SourceUnavailableError) as exc:
        raise HTTPException(status_code=503, detail="Crypto data unavailable") from exc


@app.get("/web-search")
def web_search(q: str = Query(..., min_length=3, max_length=200)) -> dict:
    """Web pages found and read for a question, as excerpts with their sources (closed test; sources/web.py)."""
    settings = get_settings()
    if not settings.searxng_url:
        raise HTTPException(status_code=404, detail="Web search is switched off")
    try:
        with httpx.Client() as client, web.page_client() as pages:
            return web.research(q, client, settings.searxng_url, settings.crawl4ai_url, settings.web_searches_per_day, settings.crawl4ai_api_token or "", pages)
    except SourceUnavailableError as exc:
        raise HTTPException(status_code=503, detail=sanitize_error(exc)) from exc


@app.get("/signals")
def get_signals(symbol: str = Query(...)) -> dict:
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    items = get_store().query_signals(validated)
    return {
        "symbol": validated,
        "status": "ok" if items else "insufficient_data",
        "signals": [s.model_dump(mode="json") for s in items],
    }


@app.get("/price-history", response_model=None)
def get_price_history(
    symbol: str = Query(...),
    range: str = Query("1M", description=f"One of {', '.join(price_history.RANGES)}"),
):
    """Daily closes for charting. Live Yahoo Finance only: no fixture fallback,
    so a provider failure is a 503 rather than invented prices."""
    validated = symbol.strip().upper()  # any exchange's ticker, not only US ones (7203.T, MC.PA)
    if not quotes.SYMBOL.fullmatch(validated):
        raise HTTPException(status_code=400, detail=f"invalid symbol: {symbol!r}")
    if range not in price_history.RANGES:
        raise HTTPException(status_code=400, detail=f"range must be one of {', '.join(price_history.RANGES)}")
    try:
        points, currency = price_history.fetch(validated, range)
    except SourceUnavailableError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "error": {"code": "provider_unavailable", "message": sanitize_error(exc), "retryable": True}
            },
        )
    return {
        "symbol": validated,
        "range": range,
        "interval": "1d",
        "price_field": "close",
        "currency": currency,
        "source": price_history.SOURCE,
        "data_mode": "live",
        "as_of": points[-1]["t"],
        "points": points,
    }


def _provider_down(exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"error": {"code": "provider_unavailable", "message": sanitize_error(exc), "retryable": True}},
    )


@app.get("/quote-search", response_model=None)
def search_quotes(q: str = Query(..., min_length=2, max_length=60)):
    """Stocks and ETFs on any exchange matching a name or ticker (Yahoo; closed testing only)."""
    if not get_settings().yahoo_quotes_enabled:
        raise HTTPException(status_code=404, detail="Quotes are switched off")
    try:
        return {"results": quotes.search(q), "source": quotes.SOURCE, "note": quotes.NOTE}
    except SourceUnavailableError as exc:
        return _provider_down(exc)


@app.get("/quote/{symbol}", response_model=None)
def get_quote(symbol: str):
    """The latest quote for one stock on any exchange (Yahoo; closed testing only, never real-time)."""
    if not get_settings().yahoo_quotes_enabled:
        raise HTTPException(status_code=404, detail="Quotes are switched off")
    wanted = symbol.strip().upper()
    if not quotes.SYMBOL.fullmatch(wanted):
        raise HTTPException(status_code=400, detail=f"invalid symbol: {symbol!r}")
    try:
        return quotes.fetch(wanted)
    except SourceUnavailableError as exc:
        return _provider_down(exc)


@app.get("/divergence")
def get_divergence(
    symbol: str = Query(...),
    as_of: datetime | None = Query(
        None,
        description="Request time (ISO 8601, default now). Must not be in the future (400). A past as_of is "
        "historical analysis and is labelled window.historical=true with a warning.",
    ),
) -> dict:
    """Where independent source types disagree (price vs insiders vs
    congressional trades vs news). Deterministic and rule-based; thresholds
    are in the response. Only live records (never sample or cached), never
    future-dated, inside the price signal's window, with a fresh price, can
    contribute to a flag (see pipeline/divergence.py). Raw stored records are
    passed so `excluded` counts every dropped record."""
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store = get_store()
    try:
        return divergence.analyze(validated, store.query_evidence(validated), store.query_signals(validated),
                                  as_of=as_of)
    except divergence.FutureAsOfError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/fundamentals/{symbol}")
def get_fundamentals(symbol: str) -> dict:
    """Key figures a company reported to the SEC (revenue, profit, cash flow, balance sheet), or for an
    ETF or mutual fund its net assets and largest holdings, with their periods and filings. Nothing is
    stored: the SEC answers in about a second."""
    try:
        validated = validate_symbol(symbol)
    except InvalidSymbolError:
        return {"symbol": symbol.strip().upper()[:12], "listed": False, "name": None, "facts": [], "derived": []}
    try:
        with httpx.Client(headers={"User-Agent": declared_user_agent()}, timeout=30.0,
                          event_hooks={"request": [_pace]}) as client:
            found = sec_facts.fetch(validated, client)
            if found is None or not found["facts"]:  # stocks never pay for the fund lookups
                fund = sec_funds.fetch(validated, client)
                if fund is not None and (fund["facts"] or found is None):
                    found = fund
    except (httpx.HTTPError, ElementTree.ParseError, ValueError, SourceUnavailableError) as exc:
        raise HTTPException(status_code=503, detail="SEC company facts unavailable") from exc
    return found or {"symbol": validated, "listed": False, "name": None, "facts": [], "derived": []}
