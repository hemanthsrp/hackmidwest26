"""Crypto market figures (price, market cap, volume, recent changes, all-time high) for chat.

One call to CoinPaprika's free ticker list (about 2,000 coins, 1.7 MB) is kept for 10 minutes,
which is how often the provider updates it, so every lookup after the first is local and a
busy chat costs a few hundred calls a month against the free plan's 20,000. If a refresh
fails, a copy under an hour old is served instead; every figure carries its own as-of time.

LICENCE: CoinPaprika's free plan is for personal use. Before the app serves other people,
move to a commercial plan or another licensed provider (docs/COMPLIANCE.md). Only this file
and its two routes know the provider.

The answer has the same shape as sec_funds.build (facts plus worked-out lines), so the rest
of the app treats it like any other reported figures. Not covered: news, history, anything
on-chain, and coins outside the provider's top 2,000.
"""

import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime

import httpx

from .sec_facts import _money

URL = "https://api.coinpaprika.com/v1/tickers"
TTL_SECONDS = 600
STALE_SECONDS = 3600
MAX_ROWS = 20_000  # the free plan returns 2,000
SYMBOL = re.compile(r"[A-Za-z0-9]{1,10}")
CHANGES = (("percent_change_1h", "1 hour"), ("percent_change_24h", "24 hours"), ("percent_change_7d", "7 days"),
           ("percent_change_30d", "30 days"), ("percent_change_1y", "1 year"))


@dataclass(frozen=True)
class Coin:
    name: str
    symbol: str
    rank: int
    updated: str
    quote: dict
    max_supply: float | None
    total_supply: float | None


_cache: tuple[float, list[Coin]] | None = None
_load_lock = threading.Lock()


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value \
        and abs(value) != float("inf") else None


def _parse(raw) -> list[Coin]:
    if not isinstance(raw, list) or len(raw) > MAX_ROWS:
        raise ValueError("CoinPaprika ticker list was malformed")
    coins = []
    for row in raw:
        try:
            quote = row["quotes"]["USD"]
            rank, price = row["rank"], _number(quote["price"])
            if isinstance(rank, bool) or not isinstance(rank, int) or rank < 1 or not price or price < 0 \
                    or not isinstance(row["symbol"], str) or not isinstance(row["name"], str):
                continue
            coins.append(Coin(row["name"], row["symbol"].upper(), rank, str(row.get("last_updated") or ""),
                              {k: _number(v) for k, v in quote.items() if k != "ath_date"} | {"ath_date": quote.get("ath_date")},
                              _number(row.get("max_supply")), _number(row.get("total_supply"))))
        except (KeyError, TypeError, AttributeError):
            continue
    if not coins:
        raise ValueError("CoinPaprika ticker list had no usable coins")
    return sorted(coins, key=lambda c: c.rank)


def load(client: httpx.Client) -> list[Coin]:
    """Coins by market-cap rank. Fresh for 10 minutes; a copy under an hour old stands in when a refresh fails."""
    global _cache
    cached = _cache
    if cached is not None and time.monotonic() - cached[0] < TTL_SECONDS:
        return cached[1]
    with _load_lock:  # single-flight: parallel cold lookups share one download
        cached = _cache
        if cached is not None and time.monotonic() - cached[0] < TTL_SECONDS:
            return cached[1]
        try:
            response = client.get(URL, params={"quotes": "USD"})
            response.raise_for_status()
            coins = _parse(response.json())
        except (httpx.HTTPError, ValueError):
            if cached is not None and time.monotonic() - cached[0] < STALE_SECONDS:
                return cached[1]
            raise
        _cache = (time.monotonic(), coins)
        return coins


def top(client: httpx.Client, count: int = 50) -> list[dict]:
    """Name and ticker of the largest coins, one per ticker (the best-ranked wins a clash)."""
    seen: set[str] = set()
    out = []
    for coin in load(client):
        if coin.symbol not in seen and len(out) < count:
            seen.add(coin.symbol)
            out.append({"symbol": coin.symbol, "name": coin.name})
    return out


def find(symbol: str, client: httpx.Client) -> Coin | None:
    wanted = symbol.strip().upper()
    return next((c for c in load(client) if c.symbol == wanted), None)  # sorted by rank: the biggest coin wins a clash


def _price(value: float) -> str:
    return f"${value:,.2f}" if value >= 1 else f"${value:.4f}" if value >= 0.01 else f"${value:.8f}"


def _day(stamp) -> str:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def build(symbol: str, coin: Coin | None) -> dict:
    out = {"symbol": symbol.strip().upper(), "listed": coin is not None, "kind": "crypto",
           "name": coin.name if coin else None, "facts": [], "derived": [], "as_of": None}
    if coin is None:
        return out
    stamp = _day(coin.updated)
    try:
        clock = datetime.fromisoformat(coin.updated.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        clock = stamp
    out["as_of"] = stamp or None
    q = coin.quote

    def add(item: str, value: str, tag: str) -> None:
        out["facts"].append({"item": item, "period": f"as of {clock}" if clock else "as of an unknown time", "value": value,
                             "tag": tag, "form": "CoinPaprika", "filed": stamp})

    add("Price (US dollars)", _price(q["price"]), "price")
    add("Rank by market capitalisation", f"#{coin.rank}", "rank")
    if q.get("market_cap"):
        add("Market capitalisation", _money(q["market_cap"], "USD"), "market_cap")
    if q.get("volume_24h") is not None:
        add("Trading volume, last 24 hours", _money(q["volume_24h"], "USD"), "volume_24h")
    for tag, label in CHANGES:
        if q.get(tag) is not None:
            add(f"Price change over {label}", f"{q[tag]:+.1f}%", tag)
    ath, ath_day = q.get("ath_price"), _day(q.get("ath_date"))
    if ath and ath_day:
        add("All-time high", f"{_price(ath)} on {ath_day}", "ath_price")
        out["derived"].append(f"The price is {abs(q['price'] - ath) / ath * 100:.1f}% "
                              + ("below" if q["price"] < ath else "above") + f" its all-time high of {_price(ath)} ({ath_day})")
    if coin.max_supply:
        add("Maximum supply", f"{coin.max_supply:,.0f}", "max_supply")
    if coin.total_supply:
        add("Total supply", f"{coin.total_supply:,.0f}", "total_supply")
    return out


def fetch(symbol: str, client: httpx.Client) -> dict:
    return build(symbol, find(symbol, client))
