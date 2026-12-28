"""Chat quotes what a company reported to the SEC, and still answers when that is unavailable."""

import httpx
import pytest

from research_api import v1
from test_chat_new_symbols import _chat
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)

REPORT = {
    "symbol": "AAPL", "listed": True, "name": "Apple Inc.", "as_of": "2026-09-26",
    "facts": [{"item": "Revenue", "period": "year ended 2026-09-26", "value": "$416.16B", "tag": "Revenues", "form": "10-K",
               "filed": "2026-10-30", "filing_url": "https://www.sec.gov/x"}],
    "derived": ["Revenue rose 6.4% from the year ended 2025-09-27 to the year ended 2026-09-26"],
}


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    v1._fundamentals_cache.clear()
    v1._listed_cache.clear()
    monkeypatch.setenv("SCRAPER_API_URL", "http://scraper.test")
    yield
    v1._fundamentals_cache.clear()


class Scraper:
    def __init__(self, body=REPORT, fail=False):
        self.body, self.fail, self.urls = body, fail, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if self.fail:
            raise httpx.ConnectError("no route")
        return httpx.Response(200, json=self.body, request=httpx.Request("GET", url))


def test_fundamentals_are_trimmed_for_the_model_and_remembered(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)

    first = v1.fundamentals("AAPL")

    assert first["company"] == "Apple Inc." and first["latest_period_end"] == "2026-09-26"
    assert first["reported"] == [{"item": "Revenue", "period": "year ended 2026-09-26", "value": "$416.16B",
                                  "tag": "Revenues", "form": "10-K", "filed": "2026-10-30"}]  # no link: it only costs tokens
    assert first["worked_out"] == REPORT["derived"]
    assert v1.fundamentals("AAPL") == first and len(scraper.urls) == 1


def test_an_unreachable_scraper_or_a_company_without_facts_gives_none_and_only_the_second_is_remembered(monkeypatch) -> None:
    down = Scraper(fail=True)
    monkeypatch.setattr(v1, "_http", down)
    assert v1.fundamentals("AAPL") is None and v1.fundamentals("AAPL") is None
    assert len(down.urls) == 2  # retried, not remembered

    empty = Scraper(body={**REPORT, "facts": []})
    monkeypatch.setattr(v1, "_http", empty)
    assert v1.fundamentals("SPY") is None and v1.fundamentals("SPY") is None
    assert len(empty.urls) == 1


def test_chat_puts_the_reported_figures_in_the_prompt(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())

    prompt = _chat(monkeypatch, "How is AAPL doing?")["messages"][0]["content"]

    assert '"fundamentals"' in prompt and "$416.16B" in prompt and "year ended 2026-09-26" in prompt
    assert "say a figure is not available rather than estimating it" in prompt


def test_chat_still_answers_without_figures_when_the_scraper_is_down(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper(fail=True))

    prompt = _chat(monkeypatch, "How is AAPL doing?")["messages"][0]["content"]

    assert '"AAPL"' in prompt and '"fundamentals"' not in prompt.split("Context: ", 1)[1]


FUND = {
    "symbol": "QQQ", "listed": True, "kind": "fund", "name": "Invesco QQQ Trust, Series 1", "as_of": "2026-09-30",
    "facts": [{"item": "Largest holding #1", "period": "as of 2026-09-30", "value": "NVIDIA Corp.: 8.35% of net assets",
               "tag": "pctVal", "form": "NPORT-P", "filed": "2026-11-30"}],
    "derived": ["The 10 largest holdings are 46.8% of net assets"],
}


def test_a_fund_gets_its_holdings_but_no_stock_style_label(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper(body=FUND))

    prompt = _chat(monkeypatch, "What does QQQ hold?")["messages"][0]["content"]
    context = prompt.split("Context: ", 1)[1]

    assert "NVIDIA Corp.: 8.35% of net assets" in context and '"kind": "fund"' in context
    assert '"assessment"' not in context  # the label rules are written for single stocks
    assert "can be months old" in prompt and "expense ratio" in prompt

    monkeypatch.setattr(v1, "_http", Scraper())  # a company keeps its label
    assert '"assessment"' in _chat(monkeypatch, "How is AAPL doing?")["messages"][0]["content"]


def test_everyday_words_and_acronyms_that_are_also_fund_tickers_are_never_looked_up(monkeypatch) -> None:
    words = {"RATE", "INDEX", "FUND", "AT", "HIGH", "TAX", "ESG", "IRS", "HOLD"}
    asked = []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: asked.append(symbol) or symbol in words)

    assert v1.chat_new_symbols("WHAT IS THE RATE ON AN INDEX FUND AT HIGH TAX? ESG IRS HOLD", set()) == []
    assert not words & set(asked)
    assert v1.chat_new_symbols("is $at a good one", set()) == ["AT"]  # a dollar sign still names the ticker


def test_a_foreign_companys_currency_reaches_the_model_with_the_rule_to_name_it(monkeypatch) -> None:
    novo = {"symbol": "NVO", "listed": True, "name": "NOVO NORDISK A S", "as_of": "2025-12-31", "currency": "DKK",
            "facts": [{"item": "Revenue", "period": "year ended 2025-12-31", "value": "DKK 309.06B", "tag": "Revenue",
                       "form": "20-F", "filed": "2026-02-04"}], "derived": []}
    monkeypatch.setattr(v1, "_http", Scraper(body=novo))

    assert v1.fundamentals("NVO")["reports_in"] == "DKK"
    prompt = _chat(monkeypatch, "How is NVO doing?")["messages"][0]["content"]

    assert '"reports_in": "DKK"' in prompt and "DKK 309.06B" in prompt
    assert "never compare or add figures in different currencies" in prompt
