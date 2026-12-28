"""Chat and the quote routes for stocks on other exchanges: which words name one, that it is never
mistaken for a US stock, and that the quote reaches the model labelled unofficial and not real-time."""

import httpx
import pytest
from fastapi.testclient import TestClient

from research_api import assessment, v1
from research_api.app import app
from test_chat_new_symbols import _chat
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)

TOYOTA = {
    "symbol": "7203.T", "listed": True, "name": "Toyota Motor Corporation", "exchange": "Tokyo", "currency": "JPY", "quoted_in": None,
    "price": 3541.0, "previous_close": 3540.0, "change": 1.0, "change_percent": 0.03, "as_of": "2026-12-28T06:24:59Z",
    "market": "closed", "source": "Yahoo Finance (yfinance)", "note": "Unofficial Yahoo Finance data. It can be delayed or wrong and is not real-time.",
}
ULVR = {**TOYOTA, "symbol": "ULVR.L", "currency": "GBP", "quoted_in": "GBp", "price": 51.11}
LVMH = {**TOYOTA, "symbol": "MC.PA", "name": "LVMH", "exchange": "Paris", "currency": "EUR", "price": 373.2}


class Scraper:
    def __init__(self, bodies=None, fail=False):
        self.bodies, self.fail, self.urls = bodies if bodies is not None else {"7203.T": TOYOTA, "MC.PA": LVMH}, fail, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if self.fail:
            raise httpx.ConnectError("no route")
        if "/quote/" in url:
            symbol = url.rsplit("/", 1)[1]
            body = self.bodies.get(symbol, {"symbol": symbol, "listed": False})
            return httpx.Response(200, json=body, request=httpx.Request("GET", url))
        return httpx.Response(200, json={"symbol": url.rsplit("/", 1)[1], "listed": False, "facts": [], "coins": []}, request=httpx.Request("GET", url))


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setenv("SCRAPER_API_URL", "http://scraper.test")
    for cache in (v1._quote_cache, v1._crypto_cache, v1._fundamentals_cache, v1._listed_cache):
        cache.clear()
    v1._coins_cache = None
    yield
    v1._quote_cache.clear()


def test_a_ticker_with_an_exchange_suffix_is_found_in_capitals_or_after_a_dollar_sign() -> None:
    assert v1.chat_quotes("How are 7203.T and RELIANCE.NS doing?")[0] == ["7203.T", "RELIANCE.NS"]
    assert v1.chat_quotes("SHOP.TO, MC.PA, ULVR.L and then 0700.HK")[0] == ["SHOP.TO", "MC.PA", "ULVR.L"]  # at most three
    assert v1.chat_quotes("what about $shop.to?")[0] == ["SHOP.TO"]
    assert v1.chat_quotes("MC.PA.")[0] == ["MC.PA"]  # a full stop after it is just the sentence ending


def test_ordinary_text_with_dots_and_lower_case_tickers_are_not_taken_for_one() -> None:
    for text in ("the U.S. market, e.g. tech, i.e. Apple Inc. and Co.", "7203.t is lower case", "version 2.0 of NVDA.com", "AAPL.XYZ", "price 3.5T"):
        assert v1.chat_quotes(text)[0] == [], text


def test_the_ticker_is_blanked_out_so_its_parts_are_never_read_as_us_tickers() -> None:
    symbols, plain = v1.chat_quotes("Is MC.PA cheaper than AAPL?")

    assert symbols == ["MC.PA"] and plain == "Is       cheaper than AAPL?" and len(plain) == len("Is MC.PA cheaper than AAPL?")


def test_the_quote_is_trimmed_for_the_model_and_remembered_thirty_seconds(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)

    first = v1.quote_figures("7203.T")

    assert first["symbol"] == "7203.T" and first["price"] == 3541.0 and first["currency"] == "JPY" and first["market"] == "closed"
    assert "listed" not in first and "quoted_in" not in first and "unit_note" not in first and "not real-time" in first["note"]
    assert v1.quote_figures("7203.T") == first and len(scraper.urls) == 1


def test_a_pence_quote_says_it_was_converted_instead_of_handing_the_model_a_unit_code(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper({"ULVR.L": ULVR}))

    got = v1.quote_figures("ULVR.L")

    assert got["currency"] == "GBP" and got["price"] == 51.11 and "quoted_in" not in got
    assert "already in GBP" in got["unit_note"] and "GBp" in got["unit_note"]


def test_an_unknown_ticker_is_remembered_and_an_unreachable_scraper_is_not(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)
    assert v1.quote_figures("ZZZZ.T") is None and v1.quote_figures("ZZZZ.T") is None and len(scraper.urls) == 1

    down = Scraper(fail=True)
    monkeypatch.setattr(v1, "_http", down)
    assert v1.quote_figures("7203.T") is None and v1.quote_figures("7203.T") is None and len(down.urls) == 2


def test_chat_puts_the_quote_in_the_prompt_unofficial_and_never_looks_the_ticker_up_as_a_us_stock(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)
    asked, ingested = [], []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: asked.append(symbol) or True)  # MC is Moelis & Co in the US
    monkeypatch.setattr(assessment, "refresh_once", lambda symbol: ingested.append(symbol) or True)

    prompt = _chat(monkeypatch, "How is MC.PA doing today?")["messages"][0]["content"]
    context = prompt.split("Context: ", 1)[1]

    assert '"quotes"' in context and '"EUR"' in context and "373.2" in context and "not real-time" in context
    assert '"research": []' in context
    assert asked == [] and ingested == []  # neither MC nor PA was treated as a US stock
    assert "never compare or add prices in different currencies" in prompt and "unofficial" in prompt
    assert "never 'today' unless as_of is today" in prompt


def test_a_question_naming_a_foreign_stock_is_not_padded_with_the_users_holdings(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())
    monkeypatch.setattr(v1, "portfolio", lambda uid: {"data": {"positions": [{"symbol": "AAPL"}]}})

    context = _chat(monkeypatch, "What is 7203.T at?")["messages"][0]["content"].split("Context: ", 1)[1]

    assert '"quotes"' in context and '"symbol": "AAPL"' not in context


def test_with_no_quote_available_chat_says_there_is_not_enough_research_without_calling_the_model(monkeypatch) -> None:
    class Stream:
        def __getattr__(self, name):
            raise AssertionError("the model was called")

    monkeypatch.setattr(v1, "_http", Scraper(fail=True))
    monkeypatch.setattr(v1.httpx, "stream", Stream())
    response = TestClient(app).post("/v1/chat/stream", headers=headers(), json={"message": "What is 7203.T at?", "preferences": {}})

    assert response.status_code == 200 and "not enough live research" in response.text


def test_the_quote_route_returns_the_quote_labelled_delayed_and_refuses_what_is_not_a_ticker(monkeypatch, database) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())
    client = TestClient(app)

    got = client.get("/v1/quotes/7203.t", headers=headers())

    assert got.status_code == 200 and got.json()["data_mode"] == "delayed"  # never "live"
    assert got.json()["data"]["price"] == 3541.0 and got.json()["data"]["currency"] == "JPY"
    assert client.get("/v1/quotes/ZZZZ.T", headers=headers()).status_code == 404
    assert client.get("/v1/quotes/A_B", headers=headers()).status_code == 400
    assert client.get("/v1/quotes/7203.T").status_code == 401


def test_the_quote_routes_say_so_when_quotes_are_switched_off_or_the_scraper_is_down(monkeypatch, database) -> None:
    class Off:
        def get(self, url, **kwargs):
            return httpx.Response(404, json={"detail": "off"}, request=httpx.Request("GET", url))

    client = TestClient(app)
    monkeypatch.setattr(v1, "_http", Off())
    assert client.get("/v1/quotes/7203.T", headers=headers()).status_code == 404
    assert client.get("/v1/quotes/search?q=toyota", headers=headers()).status_code == 404

    monkeypatch.setattr(v1, "_http", Scraper(fail=True))
    assert client.get("/v1/quotes/7203.T", headers=headers()).status_code == 503


def test_search_passes_only_plain_tickers_through(monkeypatch, database) -> None:
    class Search:
        def get(self, url, **kwargs):
            body = {"results": [{"symbol": "7203.T", "name": "TOYOTA", "exchange": "Tokyo"}, {"symbol": "../x", "name": "bad"}],
                    "source": "Yahoo Finance (yfinance)", "note": "n"}
            return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(v1, "_http", Search())
    client = TestClient(app)

    got = client.get("/v1/quotes/search?q=toyota", headers=headers())

    assert got.status_code == 200 and [r["symbol"] for r in got.json()["data"]["results"]] == ["7203.T"]
    assert client.get("/v1/quotes/search?q=t", headers=headers()).status_code == 422  # too short
