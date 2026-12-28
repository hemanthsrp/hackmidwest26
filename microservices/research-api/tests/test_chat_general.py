"""Chat answers to general questions ("what is an expense ratio?"): with no stock, sector or coin
named and nothing held, the model still answers, under rules that keep it from inventing live data."""

import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from research_api import v1
from research_api.app import app
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)

QUESTION = "What is an expense ratio?"
CANNED = "not enough live research"


@pytest.fixture(autouse=True)
def model(monkeypatch):
    """A stand-in for the chat model on both routes; returns the messages of each call."""
    calls = []

    class Stream:
        is_success = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            return iter(['data: {"choices":[{"delta":{"content":"A yearly fee."}}]}', "data: [DONE]"])

    class Client:
        def __init__(self, *args):
            pass

        def chat_completion(self, messages):
            calls.append(messages)
            return {"choices": [{"message": {"content": "A yearly fee."}}]}

    def stream(method, url, **kwargs):
        calls.append(kwargs["json"]["messages"])
        return Stream()

    for name in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "CHAT_MODEL", "EMBEDDING_MODEL"):
        monkeypatch.setenv(name, "http://model.test")
    monkeypatch.delenv("SCRAPER_API_URL", raising=False)
    monkeypatch.setattr(v1.httpx, "stream", stream)
    monkeypatch.setattr(v1, "AkamaiInferenceClient", Client)
    monkeypatch.setattr(v1, "_coins_cache", None)
    return calls


def _ask(route, message, **body):
    response = TestClient(app).post(f"/v1/chat/{route}", headers=headers(), json={"message": message, "preferences": {}, **body})
    assert response.status_code == 200
    if route == "turn":
        return response.json()["reply"], response.json()["citations"]
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "done"
    return "".join(e.get("content", "") for e in events), events[-1]["citations"]


@pytest.mark.parametrize("route", ["stream", "turn"])
def test_a_general_question_with_no_holdings_is_answered_by_the_model(model, route) -> None:
    assert _ask(route, QUESTION) == ("A yearly fee.", [])

    [messages] = model
    assert messages[0]["content"].startswith(v1._CHAT_GENERAL_RULES)
    assert json.loads(messages[0]["content"].split("Context: ", 1)[1])["research"] == []
    assert messages[-1] == {"role": "user", "content": QUESTION}


@pytest.mark.parametrize("route", ["stream", "turn"])
def test_a_link_the_model_adds_to_a_general_answer_is_removed(monkeypatch, model, route) -> None:
    monkeypatch.setattr(v1.httpx, "stream", lambda *args, **kwargs: Linked())
    monkeypatch.setattr(v1, "AkamaiInferenceClient", lambda *args: Linked())

    assert _ask(route, QUESTION) == ("See SEC guide.", [])


class Linked:
    """A model that invents a link, on either route."""

    is_success = True
    answer = "See [SEC guide](https://example.com/fees)."

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self):
        return iter(["data: " + json.dumps({"choices": [{"delta": {"content": self.answer}}]}), "data: [DONE]"])

    def chat_completion(self, messages):
        return {"choices": [{"message": {"content": self.answer}}]}


def test_a_follow_up_that_names_nothing_keeps_the_conversation(model) -> None:
    earlier = [{"role": "user", "content": QUESTION}, {"role": "assistant", "content": "A yearly fee."}]

    _ask("stream", "Why does it matter?", context=earlier)

    assert model[0][1:] == earlier + [{"role": "user", "content": "Why does it matter?"}]


@pytest.mark.parametrize("route", ["stream", "turn"])
@pytest.mark.parametrize("message", ["How is NVDA doing?", "How are technology stocks doing?"])
def test_a_named_stock_or_sector_without_research_is_not_answered_from_memory(monkeypatch, model, route, message) -> None:
    def unavailable(symbol):
        raise HTTPException(503, "Research source unavailable")

    monkeypatch.setattr(v1, "assess", unavailable)

    reply, citations = _ask(route, message)

    assert CANNED in reply and citations == [] and model == []


@pytest.mark.parametrize("route", ["stream", "turn"])
def test_a_general_question_is_still_answered_when_research_on_the_holdings_is_unavailable(monkeypatch, model, route) -> None:
    def unavailable(symbol):
        raise HTTPException(503, "Research source unavailable")

    monkeypatch.setattr(v1, "assess", unavailable)
    monkeypatch.setattr(v1, "portfolio", lambda uid: {"data": {"positions": [{"symbol": "NVDA"}]}})

    assert _ask(route, QUESTION) == ("A yearly fee.", [])
    assert model[0][0]["content"].startswith(v1._CHAT_GENERAL_RULES)


@pytest.mark.parametrize("route", ["stream", "turn"])
def test_a_question_with_research_keeps_the_research_only_rules(monkeypatch, model, route) -> None:
    monkeypatch.setattr(v1, "assess", lambda symbol: {"symbol": symbol, "evidence": [], "signals": []})

    _, citations = _ask(route, "How is NVDA doing?")

    assert [c["symbol"] for c in citations] == ["NVDA"]
    assert "Use only supplied research" in model[0][0]["content"]


@pytest.mark.parametrize("route", ["stream", "turn"])
def test_a_request_to_place_a_trade_never_reaches_the_model(model, route) -> None:
    assert "cannot place" in _ask(route, "Place an order for 5 shares")[0]
    assert model == []
