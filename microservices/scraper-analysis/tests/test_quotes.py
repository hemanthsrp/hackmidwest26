"""Stock quotes from Yahoo for any exchange: the price and the day's change are right, a closed market
and pence are handled plainly, nothing is called real-time, and Yahoo failing never invents a price."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from scraper_analysis import config
from scraper_analysis.sources import quotes
from scraper_analysis.sources.base import SourceUnavailableError

TOKYO = "Asia/Tokyo"


def bars(zone, *closes, last="2026-12-28"):
    """Daily bars ending on `last` (consecutive calendar days, enough for the tests)."""
    days = pd.date_range(end=last, periods=len(closes), freq="D", tz=zone)
    return pd.DataFrame({"Close": list(closes)}, index=days)


def meta(zone=TOKYO, price=3541.0, traded="2026-12-28 15:24:59", currency="JPY", session=("09:00", "15:30"), day="2026-12-28", **extra):
    stamp = lambda text: pd.Timestamp(text, tz=zone)
    return {"regularMarketPrice": price, "regularMarketTime": stamp(traded), "currency": currency, "longName": "Toyota Motor Corporation",
            "fullExchangeName": "Tokyo", "exchangeName": "JPX",
            "currentTradingPeriod": {"regular": {"start": stamp(f"{day} {session[0]}"), "end": stamp(f"{day} {session[1]}")}}} | extra


class FakeYahoo:
    """Stands in for the yfinance module."""

    def __init__(self, history=None, metadata=None, fail=None):
        self.history, self.metadata, self.fail, self.calls = history, metadata, fail, 0
        outer = self

        class Ticker:
            def __init__(self, symbol):
                self.symbol = symbol

            def history(self, **kwargs):
                outer.calls += 1
                outer.kwargs = kwargs
                if outer.fail:
                    raise outer.fail
                return outer.history

            @property
            def history_metadata(self):
                return outer.metadata

        self.Ticker = Ticker


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    quotes._cache.clear()
    yield
    quotes._cache.clear()


def at(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def test_a_quote_has_the_price_the_change_from_yesterdays_close_and_the_time_of_the_last_trade(monkeypatch) -> None:
    monkeypatch.setattr(quotes, "yf", FakeYahoo(bars(TOKYO, 3573.0, 3540.0, 3541.0), meta()))

    result = quotes.fetch("7203.t", now=at("2026-12-28T11:00:00+09:00"))

    assert result["symbol"] == "7203.T" and result["name"] == "Toyota Motor Corporation" and result["exchange"] == "Tokyo"
    assert result["price"] == 3541.0 and result["previous_close"] == 3540.0  # the bar before today's, not five days ago
    assert result["change"] == 1.0 and result["change_percent"] == 0.03
    assert result["currency"] == "JPY" and result["quoted_in"] is None
    assert result["as_of"] == "2026-12-28T06:24:59Z"  # the last trade, in UTC
    assert result["market"] == "open"
    assert "not real-time" in result["note"] and result["source"] == "Yahoo Finance (yfinance)"


def test_a_closed_market_shows_its_last_close_with_that_time_and_says_closed(monkeypatch) -> None:
    monkeypatch.setattr(quotes, "yf", FakeYahoo(bars(TOKYO, 3573.0, 3540.0, 3541.0), meta()))

    result = quotes.fetch("7203.T", now=at("2026-12-28T16:00:00+09:00"))

    assert result["market"] == "closed" and result["price"] == 3541.0 and result["as_of"] == "2026-12-28T06:24:59Z"


def test_when_today_has_no_bar_yet_the_last_bar_is_the_previous_close(monkeypatch) -> None:
    # A Monday morning before the first trade: the newest bar is Friday's, and that is also the last trade.
    history = bars("Europe/Paris", 368.0, 372.3, 373.2, last="2026-12-24")
    data = meta("Europe/Paris", 373.2, "2026-12-24 14:02:33", "EUR", ("09:00", "17:30"), "2026-12-24")
    monkeypatch.setattr(quotes, "yf", FakeYahoo(history, data))

    result = quotes.fetch("MC.PA", now=at("2026-12-27T10:00:00+01:00"))

    assert result["previous_close"] == 372.3 and result["change"] == 0.9 and result["market"] == "closed"


def test_london_pence_are_shown_in_pounds_with_the_original_unit_named(monkeypatch) -> None:
    data = meta("Europe/London", 5111.0, "2026-12-24 12:36:35", "GBp", ("08:00", "16:30"), "2026-12-24")
    monkeypatch.setattr(quotes, "yf", FakeYahoo(bars("Europe/London", 5000.0, 5111.0, last="2026-12-24"), data))

    result = quotes.fetch("ULVR.L", now=at("2026-12-24T13:00:00+00:00"))

    assert result["currency"] == "GBP" and result["quoted_in"] == "GBp"
    assert result["price"] == 51.11 and result["previous_close"] == 50.0 and result["change"] == 1.11 and result["change_percent"] == 2.22


def test_yahoo_asked_for_raw_closes_so_they_match_the_price(monkeypatch) -> None:
    fake = FakeYahoo(bars(TOKYO, 1.0, 2.0), meta(price=2.0))
    monkeypatch.setattr(quotes, "yf", fake)

    quotes.fetch("7203.T")

    assert fake.kwargs["auto_adjust"] is False and fake.kwargs["interval"] == "1d"


def test_an_unknown_ticker_is_unlisted_and_a_nonsense_price_is_an_outage_not_a_quote(monkeypatch) -> None:
    monkeypatch.setattr(quotes, "yf", FakeYahoo(pd.DataFrame(), {}))
    assert quotes.fetch("ZZZZ.T") == {"symbol": "ZZZZ.T", "listed": False, "name": None, "source": quotes.SOURCE, "note": quotes.NOTE}

    for bad in (-5.0, float("nan"), "3541"):
        quotes._cache.clear()
        monkeypatch.setattr(quotes, "yf", FakeYahoo(bars(TOKYO, 1.0, 2.0), meta(price=bad)))
        with pytest.raises(SourceUnavailableError):
            quotes.fetch("7203.T")


def test_a_quote_is_remembered_for_thirty_seconds_and_a_recent_copy_stands_in_when_yahoo_fails(monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(quotes.time, "monotonic", lambda: clock[0])
    fake = FakeYahoo(bars(TOKYO, 3540.0, 3541.0), meta())
    monkeypatch.setattr(quotes, "yf", fake)
    first = quotes.fetch("7203.T")
    assert quotes.fetch("7203.T") == first and fake.calls == 1

    clock[0] += quotes.TTL_SECONDS + 1
    fake.fail = ConnectionError("rate limited")
    assert quotes.fetch("7203.T") == first and fake.calls == 2  # stale but recent

    clock[0] += quotes.STALE_SECONDS
    with pytest.raises(SourceUnavailableError):
        quotes.fetch("7203.T")


def test_something_that_is_not_a_ticker_is_refused_before_yahoo_is_asked(monkeypatch) -> None:
    fake = FakeYahoo(bars(TOKYO, 1.0, 2.0), meta())
    monkeypatch.setattr(quotes, "yf", fake)

    for bad in ("", "../etc", "7203.TOKYO.X", "A B", "^GSPC", "x" * 20):
        with pytest.raises(ValueError):
            quotes.fetch(bad)
    assert fake.calls == 0


def test_search_keeps_stocks_and_etfs_with_plain_tickers_and_names_the_exchange(monkeypatch) -> None:
    class Search:
        def __init__(self, text, **kwargs):
            self.quotes = [
                {"symbol": "7203.T", "longname": "TOYOTA MOTOR CORP", "exchDisp": "Tokyo Stock Exchange", "quoteType": "EQUITY"},
                {"symbol": "TM", "shortname": "Toyota Motor Corporation", "exchange": "NYQ", "quoteType": "EQUITY"},
                {"symbol": "^N225", "shortname": "Nikkei", "quoteType": "INDEX"},
                {"symbol": "TOYOTA-FUT", "shortname": "x", "quoteType": "FUTURE"},
                {"shortname": "no symbol", "quoteType": "EQUITY"},
            ]

    monkeypatch.setattr(quotes, "yf", type("Y", (), {"Search": Search}))

    assert quotes.search("toyota") == [
        {"symbol": "7203.T", "name": "TOYOTA MOTOR CORP", "exchange": "Tokyo Stock Exchange"},
        {"symbol": "TM", "name": "Toyota Motor Corporation", "exchange": "NYQ"},
    ]
    assert quotes.search("t") == []  # too short to ask Yahoo


def test_the_routes_serve_quotes_and_search_and_can_be_switched_off(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from scraper_analysis.api import app

    monkeypatch.setattr(quotes, "yf", FakeYahoo(bars(TOKYO, 3540.0, 3541.0), meta()))
    client = TestClient(app)

    got = client.get("/quote/7203.t")
    assert got.status_code == 200 and got.json()["price"] == 3541.0
    assert client.get("/quote/%5EGSPC").status_code == 400  # ^GSPC is not a plain ticker

    monkeypatch.setattr(quotes, "yf", FakeYahoo(fail=ConnectionError("down")))
    quotes._cache.clear()
    down = client.get("/quote/7203.T")
    assert down.status_code == 503 and down.json()["error"]["code"] == "provider_unavailable"

    monkeypatch.setattr(config, "_settings", config.Settings(database_url=None, yahoo_quotes_enabled=False))
    assert client.get("/quote/7203.T").status_code == 404 and client.get("/quote-search?q=toyota").status_code == 404
