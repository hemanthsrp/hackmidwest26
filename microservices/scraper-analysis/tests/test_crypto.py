"""Crypto market figures from the provider's ticker list: parsed defensively, cached ten
minutes, served stale for up to an hour when a refresh fails, and shown with their own time."""

import httpx
import pytest

from scraper_analysis.sources import crypto


def row(symbol="BTC", name="Bitcoin", rank=1, price=49286.69, **extra):
    usd = {"price": price, "volume_24h": 12.18e9, "market_cap": 991.86e9, "percent_change_1h": 0.6, "percent_change_24h": -1.44,
           "percent_change_7d": 4.9, "percent_change_30d": -20.1, "percent_change_1y": -43.8,
           "ath_price": 126173.18, "ath_date": "2025-10-06T19:00:40Z"} | extra.pop("usd", {})
    return {"id": f"{symbol.lower()}-{name.lower()}", "name": name, "symbol": symbol, "rank": rank, "max_supply": 21_000_000,
            "total_supply": 20_124_391, "last_updated": "2026-12-26T08:11:03Z", "quotes": {"USD": usd}} | extra


class Provider:
    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.calls = rows, fail, 0

    def get(self, url, params=None):
        self.calls += 1
        if self.fail:
            return httpx.Response(429, request=httpx.Request("GET", url))
        return httpx.Response(200, json=self.rows, request=httpx.Request("GET", url))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(crypto, "_cache", None)


def test_a_coin_gets_its_figures_with_a_time_a_source_and_a_worked_out_distance_from_its_high() -> None:
    result = crypto.fetch("btc", Provider([row()]))

    facts = {f["item"]: f for f in result["facts"]}
    assert result["kind"] == "crypto" and result["name"] == "Bitcoin" and result["as_of"] == "2026-12-26"
    assert facts["Price (US dollars)"]["value"] == "$49,286.69" and facts["Price (US dollars)"]["period"] == "as of 2026-12-26 08:11 UTC"
    assert facts["Market capitalisation"]["value"] == "$991.86B" and facts["Rank by market capitalisation"]["value"] == "#1"
    assert facts["Price change over 24 hours"]["value"] == "-1.4%" and facts["Price change over 7 days"]["value"] == "+4.9%"
    assert facts["All-time high"]["value"] == "$126,173.18 on 2025-10-06" and facts["Maximum supply"]["value"] == "21,000,000"
    assert all(f["form"] == "CoinPaprika" and f["filed"] == "2026-12-26" for f in result["facts"])
    assert result["derived"] == ["The price is 60.9% below its all-time high of $126,173.18 (2025-10-06)"]


def test_small_prices_keep_their_digits_and_a_price_above_its_old_high_says_above() -> None:
    cheap = crypto.build("DOGE", crypto.find("DOGE", Provider([row("DOGE", "Dogecoin", 13, 0.04941, usd={"ath_price": 0.7529})])))
    assert next(f for f in cheap["facts"] if f["tag"] == "price")["value"] == "$0.0494"

    crypto._cache = None
    new_high = crypto.fetch("BTC", Provider([row(usd={"ath_price": 40000.0})]))
    assert new_high["derived"][0].startswith("The price is 23.2% above")


def test_a_missing_figure_is_left_out_not_filled_in() -> None:
    result = crypto.fetch("BTC", Provider([row(usd={"market_cap": None, "ath_price": None, "percent_change_1y": None}, max_supply=0)]))

    items = {f["item"] for f in result["facts"]}
    assert not items & {"Market capitalisation", "All-time high", "Price change over 1 year", "Maximum supply"}
    assert result["derived"] == [] and "Price (US dollars)" in items


def test_two_coins_with_one_ticker_go_to_the_larger_and_an_unknown_ticker_is_unlisted() -> None:
    provider = Provider([row("SOL", "Binance-Peg SOL", 270, 59.0), row("SOL", "Solana", 7, 59.99)])

    assert crypto.fetch("sol", provider)["name"] == "Solana"
    assert crypto.fetch("ZZZZ", provider) == {"symbol": "ZZZZ", "listed": False, "kind": "crypto", "name": None, "facts": [], "derived": [], "as_of": None}


def test_the_top_list_has_one_entry_per_ticker_in_rank_order() -> None:
    provider = Provider([row("SOL", "Binance-Peg SOL", 270), row("ETH", "Ethereum", 2), row("BTC"), row("SOL", "Solana", 7)])

    assert crypto.top(provider, 3) == [{"symbol": "BTC", "name": "Bitcoin"}, {"symbol": "ETH", "name": "Ethereum"}, {"symbol": "SOL", "name": "Solana"}]


def test_rows_that_are_malformed_are_skipped_and_a_list_with_none_usable_raises() -> None:
    bad = [None, {}, row(rank=0), row(rank=True), row(price=0), row(price=float("nan")), row(price="9"), {**row(), "name": 5}, {"rank": 1}]
    assert crypto._parse([*bad, row("ETH", "Ethereum", 2)])[0].symbol == "ETH"
    for raw in (bad, [], {}, None, "x", [row()] * (crypto.MAX_ROWS + 1)):
        with pytest.raises(ValueError):
            crypto._parse(raw)


def test_the_list_is_downloaded_once_per_ten_minutes_and_a_failed_refresh_serves_a_copy_under_an_hour_old(monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(crypto.time, "monotonic", lambda: clock[0])
    provider = Provider([row()])
    crypto.load(provider), crypto.find("BTC", provider)
    assert provider.calls == 1

    clock[0] += crypto.TTL_SECONDS + 1  # stale, and the provider is rate-limiting
    provider.fail = True
    assert crypto.find("BTC", provider).name == "Bitcoin" and provider.calls == 2

    clock[0] += crypto.STALE_SECONDS  # too old to stand in
    with pytest.raises(httpx.HTTPStatusError):
        crypto.load(provider)


def test_a_cold_failure_raises_instead_of_inventing_figures() -> None:
    with pytest.raises(httpx.HTTPStatusError):
        crypto.fetch("BTC", Provider([row()], fail=True))
