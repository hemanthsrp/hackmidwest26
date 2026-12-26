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
    from scraper_analysis.sources import sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    table = {"KO": sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")}
    monkeypatch.setattr(sec_tickers, "load", lambda _client: table)

    assert client.get("/symbols/ko").json() == {"symbol": "KO", "listed": True, "name": "COCA COLA CO"}
    assert client.get("/symbols/ZZZZ").json() == {"symbol": "ZZZZ", "listed": False, "name": None}
    assert client.get("/symbols/not-a-ticker!").json()["listed"] is False


def test_symbol_lookup_reports_an_unavailable_sec_list_as_503(client, monkeypatch):
    from scraper_analysis.sources import sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")

    def unavailable(_client):
        raise ValueError("SEC company_tickers.json was malformed")

    monkeypatch.setattr(sec_tickers, "load", unavailable)
    assert client.get("/symbols/KO").status_code == 503


def test_fundamentals_route_returns_the_reported_figures_and_no_facts_for_unlisted_or_invalid_words(client, monkeypatch):
    from scraper_analysis.sources import sec_facts, sec_tickers

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "folio-test test@example.invalid")
    info = sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")
    monkeypatch.setattr(sec_tickers, "load", lambda _client: {"KO": info})
    document = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
        {"end": "2026-10-02", "val": 108_000_000_000, "form": "10-Q", "filed": "2026-10-28", "accn": "0000021344-26-067844"}]}}}}}
    monkeypatch.setattr(
        sec_facts, "fetch",
        lambda symbol, _client: sec_facts.build(symbol, info, document) if symbol == "KO" else None,
    )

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

