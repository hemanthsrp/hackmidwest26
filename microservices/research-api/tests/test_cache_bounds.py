"""The process-local caches are keyed by caller input (any 1-5 letter symbol, any query
text), so each must stay bounded however many distinct keys are asked for."""

import importlib
import itertools
import string

import pytest
from fastapi.testclient import TestClient

from research_api import assessment, v1
from research_api.cache import CACHE_LIMIT, prune
from test_assessment import RecordingMaker
from test_stored_decision import REAL_DECIDE_STORED  # noqa: F401  (real_engine fixture below)
from test_v1 import database  # noqa: F401

app_module = importlib.import_module("research_api.app")
SYMBOLS = ["".join(p) for p in itertools.islice(itertools.product(string.ascii_uppercase, repeat=3), CACHE_LIMIT * 2)]


@pytest.fixture(autouse=True)
def real_engine(database, monkeypatch):  # noqa: F811
    monkeypatch.setattr(assessment, "decide_stored", REAL_DECIDE_STORED)


def test_prune_drops_expired_entries_first_then_the_ones_expiring_soonest(monkeypatch) -> None:
    monkeypatch.setattr("time.monotonic", lambda: 100.0)
    cache = {"old": (50.0, 1), "soon": (110.0, 2), "later": (200.0, 3), "latest": (300.0, 4)}

    prune(cache, limit=2)

    assert sorted(cache) == ["later", "latest"]


def test_prune_leaves_a_cache_under_its_limit_alone() -> None:
    cache = {"a": (0.0, 1)}  # already expired, but nothing needs the room
    prune(cache, limit=5)
    assert cache == {"a": (0.0, 1)}


def test_the_feed_cache_and_its_locks_stay_bounded(monkeypatch) -> None:
    monkeypatch.setenv("V1_ASSESS_CACHE_SECONDS", "300")
    monkeypatch.setattr(v1, "assess", lambda symbol: {"symbol": symbol})

    for symbol in SYMBOLS:
        v1.assess_cached(symbol)

    assert len(v1._assess_cache) <= CACHE_LIMIT
    assert len(v1._assess_locks) <= CACHE_LIMIT + 1


def test_locks_of_symbols_that_failed_are_not_kept_forever(monkeypatch) -> None:
    monkeypatch.setenv("V1_ASSESS_CACHE_SECONDS", "300")

    def failing(symbol):
        raise RuntimeError("no data")

    monkeypatch.setattr(v1, "assess", failing)
    for symbol in SYMBOLS:
        with pytest.raises(RuntimeError):
            v1.assess_cached(symbol)

    assert len(v1._assess_locks) <= CACHE_LIMIT + 1


def test_the_stored_decision_cache_stays_bounded(monkeypatch) -> None:
    monkeypatch.setattr(assessment, "get_scoring_maker", lambda: RecordingMaker())
    monkeypatch.setattr(assessment, "trigger_ingestion", lambda symbol: None)

    for symbol in SYMBOLS:
        assessment.decide_stored(symbol)

    assert len(assessment._stored_cache) <= CACHE_LIMIT


def test_the_live_assessment_cache_stays_bounded_whatever_the_query_text(monkeypatch) -> None:
    monkeypatch.setenv("ASSESSMENT_CACHE_SECONDS", "300")
    monkeypatch.setattr(assessment, "get_decision_maker", lambda: RecordingMaker())
    client = TestClient(app_module.app)

    for number in range(CACHE_LIMIT + 50):
        response = client.post(
            "/v0/research-assessments",
            json={"symbol": "AAPL", "mode": "live", "query": f"question {number}", "preferences": {"horizon": "30d", "risk_profile": "balanced"}},
        )
        assert response.status_code == 200

    assert len(app_module._LIVE_ASSESSMENT_CACHE) <= CACHE_LIMIT
