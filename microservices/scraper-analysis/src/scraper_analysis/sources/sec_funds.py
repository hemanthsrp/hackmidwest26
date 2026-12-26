"""What an ETF or mutual fund holds, from the SEC's own filings.

Funds are not in the SEC's company ticker file, so there are two lookups: the SEC's fund
ticker file (ticker -> trust CIK, series and share class), and EDGAR's filing search by
series to find the newest N-PORT report, which lists every holding and the fund's net assets.
N-PORT is public quarterly, so the figures can be months old; the report date is always shown.

The answer has the same shape as sec_facts.build (a list of facts plus worked-out lines) so
the rest of the app treats a fund's reported figures like a company's.

Not covered: expense ratio, yield and price (not in N-PORT), and funds that file no N-PORT
(commodity and crypto trusts, most money-market funds). Those come back with no facts.
"""

import heapq
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from xml.etree import ElementTree

import httpx

from . import sec_tickers
from .sec_facts import _money

MF_URL = "https://www.sec.gov/files/company_tickers_mf.json"
SEARCH_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
REPORT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/primary_doc.xml"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accn}-index.htm"
TTL_SECONDS = 24 * 3600
MAX_ROWS = 200_000  # the real file has about 29k
MAX_REPORT_BYTES = 120_000_000  # the biggest bond funds are around 20 MB
TOP_HOLDINGS = 10

ASSET_NAMES = {
    "EC": "stocks", "EP": "preferred stock", "DBT": "bonds", "ABS-MBS": "mortgage-backed securities",
    "ABS-O": "other asset-backed securities", "ABS-CBDO": "collateralized debt", "STIV": "short-term investments",
    "LON": "loans", "SN": "structured notes", "RA": "repurchase agreements", "COMM": "commodities",
    "RE": "real estate", "OTHER": "other",
}
_SERIES = re.compile(r"^S\d{9}$")
_FILING_PATH = re.compile(r"/edgar/data/(\d+)/(\d{18})/")
_ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass(frozen=True)
class FundInfo:
    cik: int
    series_id: str
    class_id: str


_cache: tuple[float, dict[str, FundInfo]] | None = None
_load_lock = threading.Lock()


def _parse(raw) -> dict[str, FundInfo]:
    fields = raw.get("fields") if isinstance(raw, dict) else None
    data = raw.get("data") if isinstance(raw, dict) else None
    needed = ("cik", "seriesId", "classId", "symbol")
    if not isinstance(fields, list) or not isinstance(data, list) or len(data) > MAX_ROWS \
            or any(name not in fields for name in needed):
        raise ValueError("SEC company_tickers_mf.json was malformed")
    at = {name: fields.index(name) for name in needed}
    table: dict[str, FundInfo] = {}
    for row in data:
        try:
            cik, series, klass, symbol = (row[at[name]] for name in needed)
            if isinstance(cik, bool) or not isinstance(cik, int) or not _SERIES.match(series):
                continue
            table.setdefault(symbol.strip().upper(), FundInfo(cik, series, str(klass)))
        except (IndexError, TypeError, AttributeError):
            continue
    if not table:
        raise ValueError("SEC company_tickers_mf.json had no usable entries")
    return table


def load(client: httpx.Client) -> dict[str, FundInfo]:
    global _cache
    cached = _cache
    if cached is not None and time.monotonic() - cached[0] < TTL_SECONDS:
        return cached[1]
    with _load_lock:  # single-flight: parallel cold lookups share one download
        cached = _cache
        if cached is not None and time.monotonic() - cached[0] < TTL_SECONDS:
            return cached[1]
        response = client.get(MF_URL)
        response.raise_for_status()
        try:
            table = _parse(response.json())
        except ValueError as exc:
            raise ValueError("SEC company_tickers_mf.json was malformed") from exc
        _cache = (time.monotonic(), table)
        return table


def lookup(symbol: str, client: httpx.Client) -> FundInfo | None:
    return load(client).get(symbol.strip().upper())


def latest_filing(client: httpx.Client, key: str) -> tuple[str, str, str] | None:
    """(cik, accession, filing date) of the newest N-PORT report for a series id or CIK, or None.

    Only plain NPORT-P filings count: an amendment may cover an older period."""
    response = client.get(SEARCH_URL, params={
        "action": "getcompany", "CIK": key, "type": "NPORT-P", "dateb": "", "owner": "include",
        "count": "10", "output": "atom"})
    response.raise_for_status()
    if "xml" not in response.headers.get("content-type", ""):
        return None  # EDGAR answers an unknown key with an HTML page
    feed = ElementTree.fromstring(response.content)
    for entry in feed.findall(f"{_ATOM}entry"):
        content = entry.find(f"{_ATOM}content")
        if content is None or content.findtext(f"{_ATOM}filing-type") != "NPORT-P":
            continue
        link = entry.find(f"{_ATOM}link")
        found = _FILING_PATH.search(link.get("href", "")) if link is not None else None
        accession = content.findtext(f"{_ATOM}accession-number")
        filed = content.findtext(f"{_ATOM}filing-date")
        if found and accession and filed:
            return found.group(1), accession, filed
    return None


def _text(element) -> str:
    return (element.text or "").strip()


def read_report(client: httpx.Client, cik: str, accession: str) -> dict:
    """Stream one N-PORT report, keeping only the totals and the few figures chat needs, so a
    20 MB bond fund costs no more memory than a small one."""
    out: dict = {"holdings": [], "net_assets": None, "name": None, "registrant": None, "series_id": None, "date": None}
    parser = ElementTree.XMLPullParser(events=("end",))
    url = REPORT_URL.format(cik=cik, nodash=accession.replace("-", ""))
    seen = 0
    with client.stream("GET", url) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            seen += len(chunk)
            if seen > MAX_REPORT_BYTES:
                raise ValueError("N-PORT report too large")
            parser.feed(chunk)
            for _, element in parser.read_events():
                tag = element.tag.rsplit("}", 1)[-1]
                if tag == "invstOrSec":
                    fields = {child.tag.rsplit("}", 1)[-1]: _text(child) for child in element}
                    try:
                        pct = float(fields["pctVal"])
                    except (KeyError, ValueError):
                        pct = None
                    if pct is not None and pct == pct:  # not NaN
                        out["holdings"].append((pct, fields.get("name") or fields.get("title") or "unnamed",
                                                fields.get("assetCat") or "OTHER", fields.get("invCountry") or ""))
                    element.clear()
                elif tag == "netAssets":
                    out["net_assets"] = _text(element)
                elif tag == "seriesName":
                    out["name"] = _text(element)
                elif tag == "regName":
                    out["registrant"] = _text(element)
                elif tag == "seriesId":
                    out["series_id"] = _text(element)
                elif tag == "repPdDate":
                    out["date"] = _text(element)
    parser.close()  # raises ParseError for a report cut off part-way, instead of passing off half of one
    return out


def _share(parts: dict, limit: int, names=None, floor=0.5) -> str:
    ranked = sorted(((v, k) for k, v in parts.items() if v >= floor), reverse=True)[:limit]
    return ", ".join(f"{(names or {}).get(k, k)} {v:.1f}%" for v, k in ranked)


def build(symbol: str, fallback_name: str | None, report: dict, accession: str, cik: str, filed: str) -> dict:
    name = report["name"] if (report["name"] or "N/A").upper() != "N/A" else None  # a UIT like SPY has no series name
    out: dict = {"symbol": symbol, "listed": True, "kind": "fund", "name": name or fallback_name or report["registrant"],
                 "facts": [], "derived": []}
    try:
        net_assets = float(report["net_assets"])
    except (TypeError, ValueError):
        return out
    if not report["holdings"] or not report["date"]:
        return out
    link = INDEX_URL.format(cik=cik, nodash=accession.replace("-", ""), accn=accession)
    period = f"as of {report['date']}"

    def add(item: str, value: str, tag: str) -> None:
        out["facts"].append({"item": item, "period": period, "value": value, "tag": tag,
                             "form": "NPORT-P", "filed": filed, "filing_url": link})

    holdings = report["holdings"]
    add("Net assets (whole fund, all share classes)", _money(net_assets, "USD"), "netAssets")
    add("Number of holdings", f"{len(holdings):,}", "invstOrSec")
    top = heapq.nlargest(TOP_HOLDINGS, holdings)
    for rank, (pct, name, _, _) in enumerate(top, 1):
        add(f"Largest holding #{rank}", f"{name}: {pct:.2f}% of net assets", "pctVal")
    out["derived"].append(f"The {len(top)} largest holdings are {sum(h[0] for h in top):.1f}% of net assets")
    by_asset, by_country = defaultdict(float), defaultdict(float)
    for pct, _, asset, country in holdings:
        by_asset[asset] += pct
        if country:
            by_country[country] += pct
    if mix := _share(by_asset, 4, ASSET_NAMES):
        out["derived"].append(f"Asset mix: {mix}")
    if len(by_country) > 1 and (countries := _share(by_country, 3, floor=1.0)):
        out["derived"].append(f"Largest countries by share of net assets: {countries}")
    out["as_of"] = report["date"]
    return out


def fetch(symbol: str, client: httpx.Client) -> dict | None:
    """What the fund held in its newest public N-PORT report, or None when the SEC lists no such fund.

    A fund in the SEC's fund file is found by its series. A single-fund trust that is only in the
    company file (SPY) is found by its CIK, and accepted only when the report names no series, so
    a multi-series trust can never return another fund's holdings."""
    fund = lookup(symbol, client)
    if fund is not None:
        key, fallback_name = fund.series_id, None
    else:
        company = sec_tickers.lookup(symbol, client)
        if company is None:
            return None
        key, fallback_name = str(company.cik), company.title
    empty = {"symbol": symbol, "listed": True, "kind": "fund", "name": fallback_name, "facts": [], "derived": []}
    filing = latest_filing(client, key)
    if filing is None:
        return empty
    cik, accession, filed = filing
    report = read_report(client, cik, accession)
    if fund is not None and report["series_id"] != fund.series_id:
        return empty  # never show another fund's holdings
    if fund is None and _SERIES.match(report["series_id"] or ""):
        return empty
    return build(symbol, fallback_name, report, accession, cik, filed)
