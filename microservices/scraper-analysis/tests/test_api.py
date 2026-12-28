import pytest
from fastapi.testclient import TestClient

from scraper_analysis.api import app
from scraper_analysis.storage import store as store_module


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch):
    # Force the in-memory store regardless of what .env has configured --
    # unit tests must stay deterministic and offline, not depend on a real
    # Postgres instance being reachable.
    monkeypatch.setattr(store_module, "_store", store_module.InMemoryEvidenceStore())
    yield
    monkeypatch.setattr(store_module, "_store", None)


@pytest.fixture
def client():
    return TestClient(app)


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ingest_run_with_sample_fallback_and_query_evidence(client):
    resp = client.post("/ingest/run", params={"symbol": "AAPL", "live": False, "tag": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAPL"
    assert body["count"] >= 1
    assert all(item["data_mode"] == "sample" for item in body["evidence"])

    resp = client.get("/evidence", params={"symbol": "AAPL"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert len(resp.json()["evidence"]) == body["count"]


def test_evidence_for_unseen_symbol_is_insufficient_data(client):
    resp = client.get("/evidence", params={"symbol": "ZZZZ"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "insufficient_data"
    assert resp.json()["evidence"] == []


def test_invalid_symbol_returns_400(client):
    resp = client.get("/evidence", params={"symbol": "not-a-symbol!"})
    assert resp.status_code == 400


def test_signals_insufficient_data_by_default(client):
    resp = client.get("/signals", params={"symbol": "AAPL"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "insufficient_data"


def test_symbol_lookup_says_whether_the_sec_lists_the_ticker(client, monkeypatch):
    from scraper_analysis.sources import sec_funds, sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    table = {"KO": sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")}
    monkeypatch.setattr(sec_tickers, "load", lambda _client: table)
    monkeypatch.setattr(sec_funds, "load", lambda _client: {"VOO": sec_funds.FundInfo(36405, "S000002839", "C1")})

    assert client.get("/symbols/ko").json() == {"symbol": "KO", "listed": True, "name": "COCA COLA CO", "kind": "stock"}
    assert client.get("/symbols/voo").json() == {"symbol": "VOO", "listed": True, "name": None, "kind": "fund"}
    assert client.get("/symbols/ZZZZ").json() == {"symbol": "ZZZZ", "listed": False, "name": None, "kind": None}
    assert client.get("/symbols/not-a-ticker!").json()["listed"] is False


def test_a_fund_file_outage_cannot_break_a_stock_lookup(client, monkeypatch):
    from scraper_analysis.sources import sec_funds, sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    monkeypatch.setattr(sec_tickers, "load", lambda _client: {"KO": sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")})

    def down(_client):
        raise ValueError("SEC company_tickers_mf.json was malformed")

    monkeypatch.setattr(sec_funds, "load", down)
    assert client.get("/symbols/KO").json()["listed"] is True
    assert client.get("/symbols/VOO").status_code == 503  # only a word the company file lacks needs the fund file


def test_symbol_lookup_reports_an_unavailable_sec_list_as_503(client, monkeypatch):
    from scraper_analysis.sources import sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")

    def unavailable(_client):
        raise ValueError("SEC company_tickers.json was malformed")

    monkeypatch.setattr(sec_tickers, "load", unavailable)
    assert client.get("/symbols/KO").status_code == 503


def test_fundamentals_route_returns_the_reported_figures_and_no_facts_for_unlisted_or_invalid_words(client, monkeypatch):
    from scraper_analysis.sources import sec_facts, sec_funds, sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    info = sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")
    monkeypatch.setattr(sec_tickers, "load", lambda _client: {"KO": info})
    document = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
        {"end": "2026-10-02", "val": 108_000_000_000, "form": "10-Q", "filed": "2026-10-28", "accn": "0000021344-26-067844"}]}}}}}
    monkeypatch.setattr(
        sec_facts, "fetch",
        lambda symbol, _client: sec_facts.build(symbol, info, document) if symbol == "KO" else None,
    )
    monkeypatch.setattr(sec_funds, "fetch", lambda symbol, _client: None)

    body = client.get("/fundamentals/ko").json()
    assert body["name"] == "COCA COLA CO" and body["facts"][0]["value"] == "$108.00B"
    assert client.get("/fundamentals/ZZZZ").json() == {"symbol": "ZZZZ", "listed": False, "name": None, "facts": [], "derived": []}
    assert client.get("/fundamentals/not-a-ticker!").json()["facts"] == []


def test_fundamentals_route_reports_an_unavailable_sec_as_503(client, monkeypatch):
    import httpx
    from scraper_analysis.sources import sec_facts

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")

    def down(symbol, _client):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(sec_facts, "fetch", down)
    assert client.get("/fundamentals/KO").status_code == 503


def test_fundamentals_route_falls_back_to_fund_holdings_only_when_a_company_has_no_facts(client, monkeypatch):
    from scraper_analysis.sources import sec_facts, sec_funds, sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    info = sec_tickers.TickerInfo(cik=884394, title="SPDR S&P 500 ETF TRUST")
    fund = {"symbol": "SPY", "listed": True, "kind": "fund", "name": info.title, "derived": [],
            "facts": [{"item": "Number of holdings", "period": "as of 2026-09-30", "value": "504", "form": "NPORT-P"}]}
    asked = []
    monkeypatch.setattr(sec_facts, "fetch", lambda symbol, _client: sec_facts.build(symbol, info, {}) if symbol == "SPY" else None)
    monkeypatch.setattr(sec_funds, "fetch", lambda symbol, _client: asked.append(symbol) or (fund if symbol in ("SPY", "VOO") else None))

    assert client.get("/fundamentals/SPY").json()["kind"] == "fund"  # company file has it, but no facts
    assert client.get("/fundamentals/VOO").json()["facts"][0]["value"] == "504"  # not in the company file at all
    assert client.get("/fundamentals/ZZZZ").json()["listed"] is False
    assert asked == ["SPY", "VOO", "ZZZZ"]

    asked.clear()
    stock = sec_facts.build("KO", info, {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
        {"end": "2026-10-02", "val": 1, "form": "10-Q", "filed": "2026-10-28", "accn": "0000021344-26-067844"}]}}}}})
    monkeypatch.setattr(sec_facts, "fetch", lambda symbol, _client: stock)
    assert client.get("/fundamentals/KO").json()["kind"] == "stock" and asked == []  # a stock never pays for fund lookups


def test_fundamentals_route_reports_a_broken_or_truncated_fund_report_as_503(client, monkeypatch):
    from xml.etree import ElementTree

    from scraper_analysis.sources import sec_facts, sec_funds

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    monkeypatch.setattr(sec_facts, "fetch", lambda symbol, _client: None)

    def truncated(symbol, _client):
        raise ElementTree.ParseError("no element found")

    monkeypatch.setattr(sec_funds, "fetch", truncated)
    assert client.get("/fundamentals/VOO").status_code == 503



def test_crypto_routes_list_the_top_coins_and_give_one_coins_figures(client, monkeypatch):
    from scraper_analysis.sources import crypto

    seen = {}
    monkeypatch.setattr(crypto, "top", lambda _client: [{"symbol": "BTC", "name": "Bitcoin"}])
    monkeypatch.setattr(crypto, "fetch", lambda symbol, _client: seen.setdefault("symbol", symbol) and crypto.build(symbol, None))

    assert client.get("/crypto").json() == {"coins": [{"symbol": "BTC", "name": "Bitcoin"}]}
    assert client.get("/crypto/btc").json()["listed"] is False and seen["symbol"] == "btc"
    assert client.get("/crypto/not-a-coin!").json()["listed"] is False  # never reaches the provider
    assert client.get("/crypto/" + "A" * 40).json()["symbol"] == "A" * 12


def test_crypto_routes_report_a_provider_outage_as_503(client, monkeypatch):
    import httpx

    from scraper_analysis.sources import crypto

    def down(*_args):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(crypto, "top", down)
    monkeypatch.setattr(crypto, "fetch", down)
    assert client.get("/crypto").status_code == 503
    assert client.get("/crypto/BTC").status_code == 503

    from scraper_analysis.sources.base import SourceUnavailableError

    def needs_key(*_args):
        raise SourceUnavailableError("COINGECKO_API_KEY is required on this deployment")

    monkeypatch.setattr(crypto, "top", needs_key)
    monkeypatch.setattr(crypto, "fetch", needs_key)
    assert client.get("/crypto").status_code == 503  # a hosted stack without a key turns crypto off
    assert client.get("/crypto/BTC").status_code == 503
