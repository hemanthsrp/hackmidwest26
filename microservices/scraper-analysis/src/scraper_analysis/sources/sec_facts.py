"""Key reported figures for one company, from the SEC's XBRL "company facts" file.

Every US filer's 10-K and 10-Q carry tagged numbers; the SEC serves them per company at
data.sec.gov (free, same declared-contact rule as the rest of EDGAR). This reads that file
and keeps a short, plain list: revenue, profit, cash flow and the balance sheet, each with
its period and the filing it came from, plus the changes worked out here so a reader (or a
small language model) never has to do the arithmetic.

Companies tag the same line differently and switch tags over time, so each line lists the
tags to try and the one reported most recently wins. A line the company stopped reporting
(its newest period far behind the company's latest) is left out rather than shown as current.

Not covered: foreign filers using IFRS (20-F/40-F), most funds, and anything without XBRL.
Those come back with no facts.
"""

from datetime import date

import httpx

from . import sec_tickers

FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FILING_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accn}-index.htm"

# (label, tags to try, unit). Flows span a period; the balance lines are a point in time.
FLOWS = (
    ("Revenue", ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                 "RevenueFromContractWithCustomerIncludingAssessedTax"), "USD"),
    ("Gross profit", ("GrossProfit",), "USD"),
    ("Operating income", ("OperatingIncomeLoss",), "USD"),
    ("Net income", ("NetIncomeLoss", "ProfitLoss"), "USD"),
    ("Diluted EPS", ("EarningsPerShareDiluted",), "USD/shares"),
    # 10-Q cash flows are year-to-date, never a single quarter, so this line has no quarter.
    ("Operating cash flow", ("NetCashProvidedByUsedInOperatingActivities",), "USD"),
)
BALANCE = (
    ("Total assets", ("Assets",)),
    ("Total liabilities", ("Liabilities",)),
    ("Shareholders' equity", ("StockholdersEquity",
                              "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")),
    ("Cash and equivalents", ("CashAndCashEquivalentsAtCarryingValue",
                              "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")),
    ("Long-term debt", ("LongTermDebtNoncurrent", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations")),
)
YEAR, QUARTER, POINT = (350, 380), (80, 100), None  # period lengths in days
# How far behind the company's newest figure a line may be and still count as current.
MAX_LAG_DAYS = {"year": 460, "quarter": 100, "point": 100}


def _day(value) -> date:
    return date.fromisoformat(value)


def _series(gaap: dict, tags: tuple, unit: str, span) -> list[dict]:
    """The best tag's rows for one kind of period, newest first, one row per period.

    "Best" is the tag whose newest row ends last (the first listed wins a tie); within a
    period the most recently filed row wins, so restated figures replace the old ones."""
    best: list[dict] = []
    for tag in tags:
        rows: dict[tuple, dict] = {}
        for raw in gaap.get(tag, {}).get("units", {}).get(unit, []):
            try:
                value = raw["val"]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                if not str(raw.get("form", "")).startswith("10-"):
                    continue
                end = _day(raw["end"])
                start = _day(raw["start"]) if "start" in raw else None
                if (span is None) != (start is None):
                    continue
                if span is not None and not span[0] <= (end - start).days <= span[1]:
                    continue
                row = {"end": end, "start": start, "value": value, "form": raw["form"],
                       "filed": _day(raw["filed"]), "accn": raw["accn"], "tag": tag}
            except (KeyError, ValueError, TypeError):
                continue
            key = (start, end)
            if key not in rows or row["filed"] > rows[key]["filed"]:
                rows[key] = row
        found = sorted(rows.values(), key=lambda r: r["end"], reverse=True)
        if found and (not best or found[0]["end"] > best[0]["end"]):
            best = found
    return best


def _money(value: float, unit: str) -> str:
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if unit == "USD/shares":
        return f"{sign}${amount:.2f}"
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if amount >= size:
            return f"{sign}${amount / size:.2f}{suffix}"
    return f"{sign}${amount:,.0f}"


def _change(new: float, old: float) -> float | None:
    """Percent change, or None when the old figure is zero or negative (the percentage then misleads)."""
    return round((new - old) / old * 100, 1) if old > 0 else None


def _a_year_earlier(rows: list[dict], row: dict) -> dict | None:
    return next((r for r in rows if 350 <= (row["end"] - r["end"]).days <= 380), None)


def build(symbol: str, info: sec_tickers.TickerInfo, data: dict) -> dict:
    """The compact answer for one company from its raw company-facts document."""
    facts_root = data.get("facts") if isinstance(data, dict) else None
    gaap = facts_root.get("us-gaap") if isinstance(facts_root, dict) else None
    out: dict = {"symbol": symbol, "listed": True, "kind": "stock", "name": info.title, "facts": [], "derived": []}
    if not isinstance(gaap, dict) or not gaap:
        return out

    lines = []  # (label, kind, rows, unit)
    for label, tags, unit in FLOWS:
        lines.append((label, "year", _series(gaap, tags, unit, YEAR), unit))
        if label != "Operating cash flow":
            lines.append((label, "quarter", _series(gaap, tags, unit, QUARTER), unit))
    for label, tags in BALANCE:
        lines.append((label, "point", _series(gaap, tags, "USD", POINT), "USD"))
    newest = max((rows[0]["end"] for _, _, rows, _ in lines if rows), default=None)
    if newest is None:
        return out
    lines = [(label, kind, rows, unit) for label, kind, rows, unit in lines
             if rows and (newest - rows[0]["end"]).days <= MAX_LAG_DAYS[kind]]

    def add(label: str, kind: str, row: dict, unit: str) -> None:
        period = {"year": "year ended", "quarter": "quarter ended", "point": "as of"}[kind]
        out["facts"].append({
            "item": label, "period": f"{period} {row['end']}", "value": _money(row["value"], unit), "tag": row["tag"],
            "form": row["form"], "filed": str(row["filed"]),
            "filing_url": FILING_URL.format(cik=info.cik, nodash=row["accn"].replace("-", ""), accn=row["accn"]),
        })

    by = {(label, kind): (rows, unit) for label, kind, rows, unit in lines}
    for label, kind, rows, unit in lines:
        add(label, kind, rows[0], unit)
        if kind != "point" and (earlier := _a_year_earlier(rows, rows[0])):
            add(label, kind, earlier, unit)

    for label in ("Revenue", "Net income"):
        for kind, wording in (("year", "year ended"), ("quarter", "quarter ended")):
            rows = by.get((label, kind), ([], ""))[0]
            earlier = _a_year_earlier(rows, rows[0]) if rows else None
            change = _change(rows[0]["value"], earlier["value"]) if earlier else None
            if change is not None:
                out["derived"].append(
                    f"{label} {'rose' if change >= 0 else 'fell'} {abs(change)}% from the {wording} "
                    f"{earlier['end']} to the {wording} {rows[0]['end']}")
    for kind, wording in (("year", "year ended"), ("quarter", "quarter ended")):
        revenue = by.get(("Revenue", kind), ([], ""))[0]
        if not revenue or revenue[0]["value"] <= 0:
            continue
        for label in ("Net income", "Operating income"):
            same = next((r for r in by.get((label, kind), ([], ""))[0] if r["end"] == revenue[0]["end"]), None)
            if same:
                out["derived"].append(
                    f"{label} margin was {round(same['value'] / revenue[0]['value'] * 100, 1)}% of revenue "
                    f"for the {wording} {same['end']}")
    out["as_of"] = str(newest)
    return out


def fetch(symbol: str, client: httpx.Client) -> dict | None:
    """Key figures for a ticker, or None when the SEC does not list it. Raises httpx errors on an outage."""
    info = sec_tickers.lookup(symbol, client)
    if info is None:
        return None
    response = client.get(FACTS_URL.format(cik=info.cik))
    if response.status_code == 404:  # a listed name with no XBRL facts (most funds)
        return build(symbol, info, {})
    response.raise_for_status()
    return build(symbol, info, response.json())
