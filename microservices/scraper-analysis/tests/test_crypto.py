"""Crypto market figures from CoinGecko's market list: parsed defensively, cached ten minutes,
served stale for up to an hour when a refresh fails, shown with their own time and source,
and asked for with the paid key only on the paid host."""

import httpx
import pytest

from scraper_analysis import config
from scraper_analysis.sources import crypto
from scraper_analysis.sources.base import SourceUnavailableError

KEY = "cg-test-key-123"


def row(symbol="btc", name="Bitcoin", rank=1, price=49123, **extra):
    return {"id": name.lower(), "symbol": symbol, "name": name, "market_cap_rank": rank, "current_price": price,
            "market_cap": 988.57e9, "total_volume": 24.57e9, "ath": 126080, "ath_date": "2025-10-06T10:57:42.000Z",
            "max_supply": 21_000_000.0, "total_supply": 20_124_390.6, "last_updated": "2026-12-26T08:28:58.000Z",
            "price_change_percentage_1h_in_currency": 0.5988, "price_change_percentage_24h_in_currency": -1.27946,
            "price_change_percentage_7d_in_currency": 4.6288, "price_change_percentage_30d_in_currency": -18.6477,
            "price_change_percentage_1y_in_currency": -44.7788} | extra


class Provider:
    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.requests = rows, fail, []

    def get(self, url, params=None, headers=None):
        self.requests.append((url, params, headers))
        if self.fail:
            return httpx.Response(429, request=httpx.Request("GET", url))
        return httpx.Response(200, json=self.rows, request=httpx.Request("GET", url))


def with_settings(monkeypatch, **values):
    monkeypatch.setattr(config, "_settings", config.Settings(database_url=None, **values))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(crypto, "_cache", None)
    with_settings(monkeypatch)


def test_a_coin_gets_its_figures_with_a_time_a_source_and_a_worked_out_distance_from_its_high() -> None:
    result = crypto.fetch("btc", Provider([row()]))

    facts = {f["item"]: f for f in result["facts"]}
    assert result["kind"] == "crypto" and result["name"] == "Bitcoin" and result["source"] == "CoinGecko" and result["as_of"] == "2026-12-26"
    assert facts["Price (US dollars)"]["value"] == "$49,123.00" and facts["Price (US dollars)"]["period"] == "as of 2026-12-26 08:28 UTC"
    assert facts["Market capitalisation"]["value"] == "$988.57B" and facts["Rank by market capitalisation"]["value"] == "#1"
    assert facts["Trading volume, last 24 hours"]["value"] == "$24.57B"
    assert facts["Price change over 24 hours"]["value"] == "-1.3%" and facts["Price change over 7 days"]["value"] == "+4.6%"
    assert facts["Price change over 1 year"]["value"] == "-44.8%"
    assert facts["All-time high"]["value"] == "$126,080.00 on 2025-10-06" and facts["Maximum supply"]["value"] == "21,000,000"
    assert all(f["form"] == "CoinGecko" and f["filed"] == "2026-12-26" for f in result["facts"])
    assert result["derived"] == ["The price is 61.0% below its all-time high of $126,080.00 (2025-10-06)"]


def test_small_prices_keep_their_digits_and_a_price_above_its_old_high_says_above() -> None:
    cheap = crypto.build("DOGE", crypto.find("DOGE", Provider([row("doge", "Dogecoin", 14, 0.04941, ath=0.7376)])))
    assert next(f for f in cheap["facts"] if f["tag"] == "price")["value"] == "$0.0494"

    crypto._cache = None
    new_high = crypto.fetch("BTC", Provider([row(ath=40000.0)]))
    assert new_high["derived"][0].startswith("The price is 22.8% above")


def test_a_missing_figure_is_left_out_not_filled_in() -> None:
    result = crypto.fetch("BTC", Provider([row(market_cap=None, ath=None, price_change_percentage_1y_in_currency=None, max_supply=None)]))

    items = {f["item"] for f in result["facts"]}
    assert not items & {"Market capitalisation", "All-time high", "Price change over 1 year", "Maximum supply"}
    assert result["derived"] == [] and "Price (US dollars)" in items


def test_two_coins_with_one_ticker_go_to_the_larger_and_an_unknown_ticker_is_unlisted() -> None:
    provider = Provider([row("sol", "Binance-Peg SOL", 270, 59.0), row("sol", "Solana", 7, 59.99)])

    assert crypto.fetch("sol", provider)["name"] == "Solana"
    assert crypto.fetch("ZZZZ", provider) == {"symbol": "ZZZZ", "listed": False, "kind": "crypto", "name": None, "facts": [],
                                              "derived": [], "as_of": None, "source": "CoinGecko"}


def test_the_top_list_has_one_entry_per_ticker_in_rank_order() -> None:
    provider = Provider([row("sol", "Binance-Peg SOL", 270), row("eth", "Ethereum", 2), row(), row("sol", "Solana", 7)])

    assert crypto.top(provider, 3) == [{"symbol": "BTC", "name": "Bitcoin"}, {"symbol": "ETH", "name": "Ethereum"}, {"symbol": "SOL", "name": "Solana"}]


def test_rows_that_are_malformed_are_skipped_and_a_list_with_none_usable_raises() -> None:
    bad = [None, {}, row(market_cap_rank=None), row(market_cap_rank=0), row(market_cap_rank=True), row(current_price=0),
           row(current_price=float("nan")), row(current_price="9"), row(current_price=None), {**row(), "name": 5}, {"market_cap_rank": 1}]
    assert crypto._parse([*bad, row("eth", "Ethereum", 2)])[0].symbol == "ETH"
    for raw in (bad, [], {}, None, "x", [row()] * (crypto.MAX_ROWS + 1)):
        with pytest.raises(ValueError):
            crypto._parse(raw)


def test_the_list_is_downloaded_once_per_ten_minutes_and_a_failed_refresh_serves_a_copy_under_an_hour_old(monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(crypto.time, "monotonic", lambda: clock[0])
    provider = Provider([row()])
    crypto.load(provider), crypto.find("BTC", provider)
    assert len(provider.requests) == 1

    clock[0] += crypto.TTL_SECONDS + 1  # stale, and the provider is rate-limiting
    provider.fail = True
    assert crypto.find("BTC", provider).name == "Bitcoin" and len(provider.requests) == 2

    clock[0] += crypto.STALE_SECONDS  # too old to stand in
    with pytest.raises(httpx.HTTPStatusError):
        crypto.load(provider)


def test_a_cold_failure_raises_instead_of_inventing_figures() -> None:
    with pytest.raises(httpx.HTTPStatusError):
        crypto.fetch("BTC", Provider([row()], fail=True))


def test_the_request_asks_for_the_250_largest_coins_with_every_change_the_answer_quotes() -> None:
    provider = Provider([row()])
    crypto.load(provider)

    (url, params, _), = provider.requests
    assert params["vs_currency"] == "usd" and params["per_page"] == "250" and params["price_change_percentage"] == "1h,24h,7d,30d,1y"


def test_a_key_goes_to_the_paid_host_in_a_header_and_nowhere_else(monkeypatch) -> None:
    with_settings(monkeypatch, coingecko_api_key=KEY)
    provider = Provider([row()])
    crypto.load(provider)

    (url, params, headers), = provider.requests
    assert url == crypto.PAID_URL and url.startswith("https://pro-api.coingecko.com/")
    assert headers == {"x-cg-pro-api-key": KEY} and KEY not in str(params)


def test_without_a_key_the_keyless_public_host_is_used_and_no_header_is_sent(monkeypatch) -> None:
    for blank in ({}, {"coingecko_api_key": ""}, {"coingecko_api_key": "   "}):
        crypto._cache = None
        with_settings(monkeypatch, **blank)
        provider = Provider([row()])
        crypto.load(provider)
        (url, params, headers), = provider.requests
        assert url == crypto.KEYLESS_URL and headers == {}


def test_a_failed_request_with_a_key_is_never_retried_on_the_keyless_host(monkeypatch) -> None:
    with_settings(monkeypatch, coingecko_api_key=KEY)
    provider = Provider([row()], fail=True)

    with pytest.raises(httpx.HTTPStatusError):
        crypto.load(provider)
    assert [r[0] for r in provider.requests] == [crypto.PAID_URL]


def test_a_deployment_that_requires_a_key_makes_no_request_without_one(monkeypatch) -> None:
    with_settings(monkeypatch, crypto_requires_key=True)
    provider = Provider([row()])

    with pytest.raises(SourceUnavailableError):
        crypto.fetch("BTC", provider)
    assert provider.requests == []

    with_settings(monkeypatch, crypto_requires_key=True, coingecko_api_key=KEY)
    assert crypto.fetch("BTC", provider)["name"] == "Bitcoin"


def test_the_key_is_redacted_from_error_text(monkeypatch) -> None:
    from scraper_analysis.sources.base import sanitize_error

    with_settings(monkeypatch, coingecko_api_key=KEY)
    assert KEY not in sanitize_error(RuntimeError(f"request failed for key {KEY}"))
