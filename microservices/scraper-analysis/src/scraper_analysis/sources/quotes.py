"""One stock's latest quote on any exchange (Tokyo, Mumbai, Toronto, Paris, London...), from Yahoo Finance.

This is the only file that knows Yahoo's shape (through the yfinance library), so a licensed provider
replaces it by returning the same dict from `fetch` and the same list from `search`.

LICENCE: Yahoo's data is unofficial and not licensed for showing to the public (docs/COMPLIANCE.md).
It is used here for closed testing until a licensed source is chosen. Nothing from it is called
real-time: depending on the exchange it can be delayed, and it can be wrong. Each answer says so.

A quote holds the price, the day's change, the currency, the time of the last trade and whether the
exchange is open. Prices some exchanges quote in a hundredth of the currency (London's pence, South
African cents, Israeli agorot) are shown in the main currency, with the original unit named. A closed
market shows its last close with that time. Not covered: pre-market and after-hours prices, history
beyond the chart route, and anything but a plain ticker (no indices or futures).
"""

import math
import re
import threading
import time
from datetime import datetime, timezone

import yfinance as yf

from .base import SourceUnavailableError

SOURCE = "Yahoo Finance (yfinance)"
NOTE = "Unofficial Yahoo Finance data. It can be delayed or wrong and is not real-time."
# Yahoo-style tickers: letters and digits, then an optional exchange suffix (7203.T, MC.PA, BRK-B).
SYMBOL = re.compile(r"[A-Z0-9]{1,12}(?:[.-][A-Z0-9]{1,4})?")
# Yahoo's name for a quote unit that is a hundredth of a currency -> (main currency, divisor).
HUNDREDTHS = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ZAC": "ZAR", "ILA": "ILS"}
TTL_SECONDS = 30  # many viewers share one Yahoo call
STALE_SECONDS = 300  # a copy this old stands in when a refresh fails
MAX_CACHED = 500

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _utc(stamp) -> datetime | None:
    try:
        moment = stamp.to_pydatetime() if hasattr(stamp, "to_pydatetime") else stamp
        if isinstance(moment, (int, float)):
            return datetime.fromtimestamp(moment, timezone.utc)
        return moment.astimezone(timezone.utc) if isinstance(moment, datetime) and moment.tzinfo else None
    except (ValueError, OSError, OverflowError):
        return None


def _is_open(meta: dict, now: datetime) -> bool | None:
    """Whether the regular session is on right now; None when Yahoo does not say."""
    try:
        regular = meta["currentTradingPeriod"]["regular"]
        start, end = _utc(regular["start"]), _utc(regular["end"])
        return bool(start and end and start <= now <= end)
    except (KeyError, TypeError):
        return None


def _build(symbol: str, history, meta: dict, now: datetime) -> dict:
    price = _number(meta.get("regularMarketPrice"))
    traded = _utc(meta.get("regularMarketTime"))
    closes = [c for c in history["Close"].dropna().tolist() if math.isfinite(c)] if "Close" in history else []
    if price is None or price <= 0 or traded is None:
        raise SourceUnavailableError(f"no usable quote for {symbol}")
    # The last daily bar is the session of the last trade (still forming while the market is open), so
    # the close before it is yesterday's; when the last trade has no bar yet, the last bar is that close.
    last_bar = history.index[-1].date() if len(history) else None
    zone = history.index.tz
    session = traded.astimezone(zone).date() if zone else traded.date()
    previous = closes[-2] if last_bar == session and len(closes) >= 2 else closes[-1] if closes else None
    unit = str(meta.get("currency") or "")
    currency = HUNDREDTHS.get(unit, unit)
    scale = 100 if unit in HUNDREDTHS else 1
    price, previous = price / scale, (previous / scale if previous else None)
    change = round(price - previous, 6) if previous else None
    return {
        "symbol": symbol, "listed": True, "name": meta.get("longName") or meta.get("shortName"),
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
        "currency": currency, "quoted_in": unit if unit in HUNDREDTHS else None,
        "price": round(price, 6), "previous_close": round(previous, 6) if previous else None,
        "change": change, "change_percent": round(change / previous * 100, 2) if change is not None else None,
        "as_of": traded.isoformat().replace("+00:00", "Z"),
        "market": {True: "open", False: "closed", None: "unknown"}[_is_open(meta, now)],
        "source": SOURCE, "note": NOTE,
    }


def fetch(symbol: str, now: datetime | None = None) -> dict:
    """The quote for one ticker. `listed` is False for an unknown ticker; provider failures raise
    SourceUnavailableError. Remembered 30 seconds; a copy under five minutes old stands in on a failure."""
    wanted = symbol.strip().upper()
    if not SYMBOL.fullmatch(wanted):
        raise ValueError(f"not a ticker: {symbol!r}")
    hit = _cache.get(wanted)
    if hit and time.monotonic() - hit[0] < TTL_SECONDS:
        return hit[1]
    with _lock:  # one Yahoo call per ticker at a time
        hit = _cache.get(wanted)
        if hit and time.monotonic() - hit[0] < TTL_SECONDS:
            return hit[1]
        try:
            ticker = yf.Ticker(wanted)
            history = ticker.history(period="5d", interval="1d", auto_adjust=False)  # raw closes, to match the price
            meta = ticker.history_metadata or {}
            if history.empty or not meta.get("regularMarketPrice"):
                result = {"symbol": wanted, "listed": False, "name": None, "source": SOURCE, "note": NOTE}
            else:
                result = _build(wanted, history, meta, now or datetime.now(timezone.utc))
        except SourceUnavailableError:
            raise
        except Exception as exc:  # yfinance raises assorted network and parse errors
            if hit and time.monotonic() - hit[0] < STALE_SECONDS:
                return hit[1]
            raise SourceUnavailableError(str(exc)) from exc
        if len(_cache) >= MAX_CACHED:
            _cache.clear()
        _cache[wanted] = (time.monotonic(), result)
        return result


def search(query: str, limit: int = 8) -> list[dict]:
    """Stocks and ETFs whose name or ticker matches, on any exchange."""
    text = query.strip()[:60]
    if len(text) < 2:
        return []
    try:
        found = yf.Search(text, max_results=limit, news_count=0).quotes
    except Exception as exc:
        raise SourceUnavailableError(str(exc)) from exc
    out = []
    for row in found if isinstance(found, list) else []:
        symbol = str(row.get("symbol") or "").upper() if isinstance(row, dict) else ""
        if SYMBOL.fullmatch(symbol) and row.get("quoteType") in ("EQUITY", "ETF"):
            out.append({"symbol": symbol, "name": row.get("longname") or row.get("shortname"),
                        "exchange": row.get("exchDisp") or row.get("exchange")})
    return out[:limit]
