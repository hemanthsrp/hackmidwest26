"""Chat answers about any US-listed stock, not only the covered ones: a ticker the SEC lists
is ingested on demand (capped), then answered from what was stored."""

import itertools
import string
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from research_api import assessment, v1
from research_api.app import app
from research_api.cache import CACHE_LIMIT
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    v1._listed_cache.clear()
    v1._on_demand.clear()
    monkeypatch.delenv("ON_DEMAND_INGESTS_PER_HOUR", raising=False)
    yield
    v1._listed_cache.clear()
    v1._on_demand.clear()


LISTED = {"KO", "PEP", "BA"}


def test_a_named_listed_ticker_outside_coverage_is_found_in_capitals_or_with_a_dollar_sign(monkeypatch) -> None:
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: symbol in LISTED)

    assert v1.chat_new_symbols("How is KO doing?", set()) == ["KO"]
    assert v1.chat_new_symbols("what about $pep", set()) == ["PEP"]
    assert v1.chat_new_symbols("how is ko doing", set()) == []  # lower case without $ is just a word


def test_common_words_covered_stocks_and_unlisted_words_are_not_treated_as_new_tickers(monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: asked.append(symbol) or symbol in LISTED | {"IT", "ALL"})

    assert v1.chat_new_symbols("IT said ALL of THEM sold", set()) == []
    assert "IT" not in asked and "ALL" not in asked  # never even looked up
    assert v1.chat_new_symbols("KO versus AAPL", {"AAPL"}) == ["KO"]


def test_at_most_two_new_tickers_and_ten_lookups_per_message(monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: asked.append(symbol) or True)

    assert len(v1.chat_new_symbols("KO PEP BA", set())) == 2

    asked.clear()
    shouting = " ".join("".join(p) for p in itertools.islice(itertools.product(string.ascii_uppercase, repeat=3), 50))
    v1.chat_new_symbols(shouting + " XYZ", set(), limit=99)
    assert len(asked) == 10


def test_sec_listing_is_remembered_and_an_unreachable_scraper_is_not(monkeypatch) -> None:
    monkeypatch.setenv("SCRAPER_API_URL", "http://scraper.test")
    calls = []

    class Client:
        def get(self, url):
            calls.append(url)
            if "DOWN" in url:
                raise httpx.ConnectError("no route")
            return httpx.Response(200, json={"listed": url.endswith("/KO")}, request=httpx.Request("GET", url))

    monkeypatch.setattr(v1, "_http", Client())

    assert v1.sec_listed("KO") is True and v1.sec_listed("KO") is True
    assert v1.sec_listed("ZZZ") is False and v1.sec_listed("ZZZ") is False
    assert len(calls) == 2  # one per symbol; the repeats came from memory
    assert v1.sec_listed("DOWN") is False and v1.sec_listed("DOWN") is False
    assert len(calls) == 4  # the failure was retried, not remembered


def test_chat_triggered_ingests_have_an_hourly_ceiling(monkeypatch) -> None:
    monkeypatch.setenv("ON_DEMAND_INGESTS_PER_HOUR", "2")
    assert [v1.on_demand_allowed() for _ in range(3)] == [True, True, False]

    v1._on_demand[:] = [time.monotonic() - 3601, time.monotonic() - 3601]  # an hour on, the room is back
    assert v1.on_demand_allowed() is True


def test_a_named_new_ticker_leads_and_replaces_the_held_fallback() -> None:
    holdings = [{"symbol": "ZZZ"}]
    assert v1.chat_symbols("anything", holdings) == ["ZZZ"]
    assert v1.chat_symbols("how is KO", holdings, ["KO"]) == ["KO"]


def _chat(monkeypatch, message):
    monkeypatch.setattr(v1, "assess_cached", lambda symbol: {"symbol": symbol, "evidence": [], "signals": [], "assessment": {"label": "hold"}})
    monkeypatch.setattr(v1, "chat_matches", lambda symbol, question: [])
    monkeypatch.setattr(v1.InferenceSettings, "from_environ", lambda _: type("S", (), {"base_url": "http://x", "api_key": "k", "chat_model": "m"})())
    sent = {}

    class Stream:
        is_success = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            return iter(['data: {"choices":[{"delta":{"content":"ok"}}]}', "data: [DONE]"])

    def stream(method, url, **kwargs):
        sent.update(kwargs["json"])
        return Stream()

    monkeypatch.setattr(v1.httpx, "stream", stream)
    response = TestClient(app).post("/v1/chat/stream", headers=headers(), json={"message": message, "preferences": {}})
    assert response.status_code == 200
    return sent


def test_chat_ingests_a_new_ticker_then_answers_from_it(monkeypatch) -> None:
    ingested = []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: symbol in LISTED)
    monkeypatch.setattr(assessment, "refresh_once", lambda symbol: ingested.append(symbol) or True)

    sent = _chat(monkeypatch, "Is KO a good dividend stock?")

    assert ingested == ["KO"]
    assert '"KO"' in sent["messages"][0]["content"]


def test_chat_does_not_ingest_a_covered_stock_or_a_question_naming_no_new_ticker(monkeypatch) -> None:
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: symbol in LISTED)
    monkeypatch.setattr(assessment, "refresh_once", lambda symbol: pytest.fail("no ingest expected"))

    _chat(monkeypatch, "How is AAPL doing?")
    _chat(monkeypatch, "What happened in the market today?")


def test_chat_still_answers_when_the_ingest_fails_and_skips_it_over_the_ceiling(monkeypatch) -> None:
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: symbol in LISTED)

    def failing(symbol):
        raise RuntimeError("scraper down")

    monkeypatch.setattr(assessment, "refresh_once", failing)
    assert '"KO"' in _chat(monkeypatch, "KO?")["messages"][0]["content"]

    monkeypatch.setenv("ON_DEMAND_INGESTS_PER_HOUR", "0")
    monkeypatch.setattr(assessment, "refresh_once", lambda symbol: pytest.fail("ceiling should stop the ingest"))
    assert '"KO"' in _chat(monkeypatch, "KO?")["messages"][0]["content"]


def test_the_ingest_window_state_stays_bounded_however_many_tickers_are_asked_for(monkeypatch) -> None:
    monkeypatch.setattr(assessment, "trigger_ingestion", lambda symbol: None)
    assessment.reset()
    symbols = ["".join(p) for p in itertools.islice(itertools.product(string.ascii_uppercase, repeat=3), CACHE_LIMIT * 2)]

    for symbol in symbols:
        assessment.refresh_once(symbol)

    assert len(assessment._ingest_until) <= CACHE_LIMIT
    assert len(assessment._ingest_locks) <= CACHE_LIMIT + 1
