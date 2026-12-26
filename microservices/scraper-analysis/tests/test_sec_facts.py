"""Key reported figures from the SEC's company-facts file: the right tag, the right period,
no stale figure shown as current, and the arithmetic done in code."""

import httpx
import pytest

from scraper_analysis.sources import sec_facts, sec_tickers

INFO = sec_tickers.TickerInfo(cik=21344, title="COCA COLA CO")


def row(end, val, start=None, form="10-K", filed="2026-02-20", accn="0000021344-26-000001"):
    entry = {"end": end, "val": val, "form": form, "filed": filed, "accn": accn, "fy": 2025, "fp": "FY"}
    if start:
        entry["start"] = start
    return entry


def company(**tags):
    """A company-facts document; each tag maps to its USD rows (EPS tags to USD/shares)."""
    gaap = {}
    for tag, rows in tags.items():
        unit = "USD/shares" if "PerShare" in tag else "USD"
        gaap[tag] = {"units": {unit: rows}}
    return {"facts": {"us-gaap": gaap}}


def facts_by_item(result):
    return {(f["item"], f["period"]): f for f in result["facts"]}


def test_the_tag_reported_most_recently_wins_over_an_old_one_listed_first() -> None:
    data = company(
        Revenues=[row("2018-09-29", 100, start="2017-10-01")],
        RevenueFromContractWithCustomerExcludingAssessedTax=[row("2025-12-31", 47_941_000_000, start="2025-01-01")],
        Assets=[row("2025-12-31", 100_000_000_000)],
    )

    revenue = facts_by_item(sec_facts.build("KO", INFO, data))[("Revenue", "year ended 2025-12-31")]

    assert revenue["value"] == "$47.94B"
    assert revenue["tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"  # which line of the filing it is
    assert revenue["form"] == "10-K" and revenue["filed"] == "2026-02-20"
    assert "0000021344-26-000001-index.htm" in revenue["filing_url"]


def test_a_quarter_is_the_three_month_figure_not_the_year_to_date_one_with_the_same_end_date() -> None:
    data = company(
        Revenues=[
            row("2026-10-02", 39_232_000_000, start="2026-01-01", form="10-Q"),  # year to date, listed first
            row("2026-10-02", 13_380_000_000, start="2026-07-04", form="10-Q"),
            row("2025-09-26", 12_460_000_000, start="2025-06-28", form="10-Q"),
        ],
    )

    got = facts_by_item(sec_facts.build("KO", INFO, data))

    assert got[("Revenue", "quarter ended 2026-10-02")]["value"] == "$13.38B"
    assert got[("Revenue", "quarter ended 2025-09-26")]["value"] == "$12.46B"
    assert not any("$39" in f["value"] for f in got.values())
    assert "Revenue rose 7.4% from the quarter ended 2025-09-26 to the quarter ended 2026-10-02" in (
        sec_facts.build("KO", INFO, data)["derived"]
    )


def test_a_restated_figure_replaces_the_one_first_filed() -> None:
    data = company(
        NetIncomeLoss=[
            row("2025-12-31", 10_000_000_000, start="2025-01-01", filed="2026-02-20"),
            row("2025-12-31", 9_000_000_000, start="2025-01-01", filed="2027-02-20", accn="0000021344-27-000009"),
        ],
    )

    got = facts_by_item(sec_facts.build("KO", INFO, data))

    assert got[("Net income", "year ended 2025-12-31")]["value"] == "$9.00B"


def test_a_line_the_company_stopped_reporting_is_left_out_not_shown_as_current() -> None:
    data = company(
        Assets=[row("2026-10-02", 108_000_000_000, form="10-Q")],
        LongTermDebt=[row("2024-03-29", 40_000_000_000, form="10-Q")],
        Liabilities=[row("2026-10-02", 70_000_000_000, form="10-Q")],
    )

    items = {f["item"] for f in sec_facts.build("KO", INFO, data)["facts"]}

    assert items == {"Total assets", "Total liabilities"}


def test_changes_and_margins_are_worked_out_and_skipped_when_the_old_figure_makes_them_meaningless() -> None:
    data = company(
        Revenues=[row("2025-12-31", 200, start="2025-01-01"), row("2024-12-31", 100, start="2024-01-01")],
        NetIncomeLoss=[row("2025-12-31", 50, start="2025-01-01"), row("2024-12-31", -10, start="2024-01-01")],
    )

    derived = sec_facts.build("KO", INFO, data)["derived"]

    assert "Revenue rose 100.0% from the year ended 2024-12-31 to the year ended 2025-12-31" in derived
    assert "Net income margin was 25.0% of revenue for the year ended 2025-12-31" in derived
    assert not any(d.startswith("Net income rose") or d.startswith("Net income fell") for d in derived)


def test_amounts_read_naturally() -> None:
    assert sec_facts._money(5_090_000_000_000, "USD") == "$5.09T"
    assert sec_facts._money(861_140_000, "USD") == "$861.14M"
    assert sec_facts._money(-147_780_000_000, "USD") == "-$147.78B"
    assert sec_facts._money(1234, "USD") == "$1,234"
    assert sec_facts._money(3.04, "USD/shares") == "$3.04"


def test_rows_that_are_malformed_or_from_other_forms_are_skipped_without_failing() -> None:
    data = company(
        Revenues=[
            row("not-a-date", 1, start="2025-01-01"),
            {"end": "2025-12-31", "start": "2025-01-01", "form": "10-K", "filed": "2026-02-20"},  # no value
            row("2025-12-31", True, start="2025-01-01"),  # a boolean is not a figure
            row("2025-12-31", 77, start="2025-01-01", form="8-K"),
            row("2025-12-31", 88, start="2025-01-01"),
        ],
    )

    got = facts_by_item(sec_facts.build("KO", INFO, data))

    assert got[("Revenue", "year ended 2025-12-31")]["value"] == "$88"


@pytest.mark.parametrize("data", [{}, {"facts": {}}, {"facts": {"ifrs-full": {"Revenue": {}}}}, {"facts": {"us-gaap": {}}}, [], None])
def test_a_company_without_us_gaap_facts_has_none(data) -> None:
    result = sec_facts.build("TSM", INFO, data)

    assert result["listed"] is True and result["facts"] == [] and result["derived"] == []


class FakeClient:
    def __init__(self, status=200, body=None):
        self.status, self.body, self.urls = status, body, []

    def get(self, url):
        self.urls.append(url)
        return httpx.Response(self.status, json=self.body, request=httpx.Request("GET", url))


def test_fetch_asks_for_the_companys_file_and_treats_404_and_unlisted_as_no_facts(monkeypatch) -> None:
    monkeypatch.setattr(sec_tickers, "load", lambda _client: {"KO": INFO})
    client = FakeClient(body=company(Assets=[row("2026-10-02", 1, form="10-Q")]))

    assert sec_facts.fetch("KO", client)["facts"][0]["item"] == "Total assets"
    assert client.urls == ["https://data.sec.gov/api/xbrl/companyfacts/CIK0000021344.json"]

    assert sec_facts.fetch("KO", FakeClient(status=404))["facts"] == []
    assert sec_facts.fetch("ZZZZ", FakeClient()) is None
    with pytest.raises(httpx.HTTPStatusError):
        sec_facts.fetch("KO", FakeClient(status=500))
