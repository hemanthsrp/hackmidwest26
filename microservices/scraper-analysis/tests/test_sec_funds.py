"""What an ETF or mutual fund holds, read from the SEC's N-PORT reports: the right filing, the
right date, sorted holdings, and nothing from another fund."""

from contextlib import contextmanager
from xml.etree import ElementTree

import httpx
import pytest

from scraper_analysis.sources import sec_funds, sec_tickers

SERIES = "S000002839"
ATOM_HEAD = '<?xml version="1.0" encoding="ISO-8859-1" ?><feed xmlns="http://www.w3.org/2005/Atom">'


def entry(kind, accession, filed, cik=36405):
    nodash = accession.replace("-", "")
    return (f'<entry><link href="https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accession}-index.htm"/>'
            f"<content><accession-number>{accession}</accession-number><filing-date>{filed}</filing-date>"
            f"<filing-type>{kind}</filing-type></content></entry>")


def feed(*entries):
    return (ATOM_HEAD + "".join(entries) + "</feed>").encode()


def holding(name, pct, asset="EC", country="US", skip_asset=False):
    return (f"<invstOrSec><name>{name}</name><valUSD>1</valUSD><pctVal>{pct}</pctVal>"
            + ("" if skip_asset else f"<assetCat>{asset}</assetCat>") + f"<invCountry>{country}</invCountry></invstOrSec>")


def report(holdings, series=SERIES, name="Test 500 Index Fund", date="2026-09-30", net="1000000000", period_end="2026-12-31"):
    series_xml = f"<seriesName>{name}</seriesName>" + (f"<seriesId>{series}</seriesId>" if series else "")
    return (f'<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData><genInfo><regName>TEST TRUST</regName>'
            f"{series_xml}<repPdEnd>{period_end}</repPdEnd><repPdDate>{date}</repPdDate></genInfo>"
            f"<fundInfo><totAssets>1</totAssets><netAssets>{net}</netAssets></fundInfo>"
            f"<invstOrSecs>{''.join(holdings)}</invstOrSecs></formData></edgarSubmission>").encode()


class Sec:
    """A stand-in SEC: the fund file, the filing search and the report documents."""

    def __init__(self, search=None, doc=None, html=False, status=200, funds=None):
        self.search, self.doc, self.html, self.status, self.urls = search, doc, html, status, []
        self.funds = funds if funds is not None else {SERIES: None}

    def get(self, url, params=None):
        self.urls.append((url, params))
        if self.html:
            return httpx.Response(200, content=b"<!DOCTYPE HTML><html><body>No such company<br></body></html>", headers={"content-type": "text/html"},
                                  request=httpx.Request("GET", url))
        return httpx.Response(self.status, content=self.search, headers={"content-type": "application/xml"},
                              request=httpx.Request("GET", url))

    @contextmanager
    def stream(self, method, url):
        self.urls.append((url, None))
        yield httpx.Response(200, content=self.doc, request=httpx.Request(method, url))


@pytest.fixture(autouse=True)
def tables(monkeypatch):
    monkeypatch.setattr(sec_funds, "load", lambda _client: {"VOO": sec_funds.FundInfo(36405, SERIES, "C1")})
    monkeypatch.setattr(sec_tickers, "load", lambda _client: {"SPY": sec_tickers.TickerInfo(884394, "SPDR S&P 500 ETF TRUST")})


def test_the_newest_report_is_read_with_sorted_holdings_the_report_date_and_a_plain_net_assets_label() -> None:
    sec = Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")),
              report([holding("Small Co", "0.06"), holding("Big Co", "8.1"), holding("Mid Co", "3.2"), holding("Bond", "2.0", "DBT", "GB")]))

    result = sec_funds.fetch("VOO", sec)

    assert result["kind"] == "fund" and result["name"] == "Test 500 Index Fund" and result["as_of"] == "2026-09-30"
    facts = {f["item"]: f for f in result["facts"]}
    assert facts["Largest holding #1"]["value"] == "Big Co: 8.10% of net assets"
    assert facts["Largest holding #2"]["value"] == "Mid Co: 3.20% of net assets"
    assert facts["Net assets (whole fund, all share classes)"]["value"] == "$1.00B"
    assert facts["Number of holdings"]["value"] == "4"
    assert all(f["period"] == "as of 2026-09-30" and f["filed"] == "2026-11-27" for f in result["facts"])  # not the fiscal year end
    assert "The 4 largest holdings are 13.4% of net assets" in result["derived"]
    assert "Asset mix: stocks 11.4%, bonds 2.0%" in result["derived"]
    assert sec.urls[0][1]["CIK"] == SERIES and "000003640526000657/primary_doc.xml" in sec.urls[1][0]


def test_an_amendment_listed_first_is_skipped_for_the_plain_report() -> None:
    sec = Sec(feed(entry("NPORT-P/A", "0000036405-26-000999", "2026-12-01"), entry("NPORT-P", "0000036405-26-000657", "2026-11-27")),
              report([holding("Big Co", "8.1")]))

    sec_funds.fetch("VOO", sec)

    assert "000003640526000657" in sec.urls[1][0]


@pytest.mark.parametrize("search", [feed(), feed(entry("NPORT-P/A", "0000036405-26-000999", "2026-12-01"))])
def test_a_fund_with_no_plain_report_has_no_facts(search) -> None:
    result = sec_funds.fetch("VOO", Sec(search))

    assert result["listed"] is True and result["facts"] == [] and result["derived"] == []


def test_an_unknown_key_that_edgar_answers_with_a_web_page_has_no_facts() -> None:
    assert sec_funds.fetch("VOO", Sec(html=True))["facts"] == []


@pytest.mark.parametrize("doc", [report([holding("A", "5")], net=""), report([holding("A", "5")], date=""), report([])])
def test_a_report_without_net_assets_a_date_or_holdings_has_no_facts(doc) -> None:
    sec = Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")), doc)

    assert sec_funds.fetch("VOO", sec)["facts"] == []


def test_a_malformed_report_or_search_raises_instead_of_inventing_figures() -> None:
    with pytest.raises(ElementTree.ParseError):
        sec_funds.fetch("VOO", Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")), b"<edgarSubmission><oops"))
    with pytest.raises(httpx.HTTPStatusError):
        sec_funds.fetch("VOO", Sec(status=500))


def test_another_funds_report_is_never_shown() -> None:
    sec = Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")), report([holding("Big Co", "8.1")], series="S000000042"))

    assert sec_funds.fetch("VOO", sec)["facts"] == []


def test_a_single_fund_trust_is_found_by_cik_but_a_multi_series_trust_is_refused() -> None:
    uit = Sec(feed(entry("NPORT-P", "0001410368-26-123764", "2026-11-25", cik=884394)),
              report([holding("Big Co", "8.1")], series=None, name="N/A"))
    result = sec_funds.fetch("SPY", uit)

    assert result["name"] == "SPDR S&P 500 ETF TRUST" and result["facts"][0]["value"] == "$1.00B"
    assert uit.urls[0][1]["CIK"] == "884394"

    trust = Sec(feed(entry("NPORT-P", "0001410368-26-123764", "2026-11-25", cik=884394)), report([holding("Big Co", "8.1")]))
    assert sec_funds.fetch("SPY", trust)["facts"] == []


def test_a_ticker_in_neither_file_is_not_a_fund() -> None:
    assert sec_funds.fetch("ZZZZ", Sec()) is None


def test_holdings_without_a_percentage_are_skipped_and_without_a_category_count_as_other() -> None:
    sec = Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")),
              report([holding("A", "5", skip_asset=True), "<invstOrSec><name>B</name></invstOrSec>", holding("C", "nan")]))

    result = sec_funds.fetch("VOO", sec)

    assert next(f for f in result["facts"] if f["item"] == "Number of holdings")["value"] == "1"
    assert "Asset mix: other 5.0%" in result["derived"]


def test_a_report_over_the_size_cap_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(sec_funds, "MAX_REPORT_BYTES", 100)
    sec = Sec(feed(entry("NPORT-P", "0000036405-26-000657", "2026-11-27")), report([holding("Big Co", "8.1")]))

    with pytest.raises(ValueError, match="too large"):
        sec_funds.fetch("VOO", sec)


def test_the_fund_file_is_read_by_column_name_and_rows_that_are_malformed_are_skipped() -> None:
    table = sec_funds._parse({
        "fields": ["symbol", "classId", "seriesId", "cik"],
        "data": [["voo", "C1", "S000002839", 36405], ["BAD", "C2", "not-a-series", 1], ["SHORT"], ["X", "C3", "S000000001", True]],
    })

    assert table == {"VOO": sec_funds.FundInfo(36405, "S000002839", "C1")}
    for bad in ({}, {"fields": ["cik"], "data": []}, {"fields": ["cik", "seriesId", "classId", "symbol"], "data": []}, [], None):
        with pytest.raises(ValueError):
            sec_funds._parse(bad)
