"""Chat follow-ups: a short question that names nothing ("why did it fall this week?") is rewritten with what it
points to, using the earlier turns, before Folio looks for its subject. The rewrite only chooses the research and the
search; the model still answers the user's own words, and any failure leaves the question as asked."""

import json

import pytest

from research_api import v1
from test_chat_web import Net, chat, fresh  # noqa: F401  (fake network, chat helper, autouse fixture)
from test_v1 import database  # noqa: F401

EARLIER = [
    {"role": "user", "content": "Tell me about AAPL"},
    {"role": "assistant", "content": "AAPL is rated hold; evidence leans mixed."},
    {"role": "user", "content": "why did it fall this week?"},
]


def rewriter(net):
    return [c[2]["messages"][0]["content"] for c in net.calls if c[0] == "post" and c[2]["messages"][0]["content"].startswith(v1._FOLLOW_UP)]


def context_of(sent):
    return json.loads(sent["messages"][0]["content"].split("Context: ", 1)[1])


def stub_research(monkeypatch):
    asked = []
    monkeypatch.setattr(v1, "assess_cached", lambda symbol: {"symbol": symbol, "evidence": [], "signals": [], "assessment": {"label": "hold"}})
    monkeypatch.setattr(v1, "chat_matches", lambda symbol, question: asked.append(question) or [])
    return asked


def test_a_follow_up_gets_the_research_of_the_company_it_points_to(monkeypatch) -> None:
    net = Net(rewrite="Why did AAPL fall this week?")
    monkeypatch.setattr(v1, "_http", net)
    asked = stub_research(monkeypatch)

    sent, text = chat(monkeypatch, "why did it fall this week?", context=EARLIER)

    context = context_of(sent)
    assert [r["symbol"] for r in context["research"]] == ["AAPL"] and context["question_in_full"] == "Why did AAPL fall this week?"
    assert asked == ["Why did AAPL fall this week?"] and "web" not in context
    assert [m["content"] for m in sent["messages"][1:]][-1] == "why did it fall this week?"  # the model still answers the user's words
    assert '"citations":[{"symbol":"AAPL"' in text.replace(" ", "")
    assert len(rewriter(net)) == 1 and "Tell me about AAPL" in rewriter(net)[0]


def test_a_follow_up_about_a_topic_searches_the_web_for_the_filled_in_question(monkeypatch) -> None:
    net = Net(rewrite="What did the Bank of England decide this week?", route="bank of england decision")
    monkeypatch.setattr(v1, "_http", net)
    earlier = [{"role": "user", "content": "What did the Fed decide this week?"}, {"role": "assistant", "content": "The Fed held rates."}, {"role": "user", "content": "and the Bank of England?"}]

    sent, _ = chat(monkeypatch, "and the Bank of England?", context=earlier)

    router = [c[2]["messages"][0]["content"] for c in net.calls if c[0] == "post" and c[2]["messages"][0]["content"].startswith(v1._WEB_ROUTER)][0]
    assert "What did the Bank of England decide this week?" in router and ("get", "http://scraper.test/web-search", {"q": "bank of england decision"}) in net.calls
    assert context_of(sent)["question_in_full"] == "What did the Bank of England decide this week?"


@pytest.mark.parametrize("message, context, why", [
    ("What is NVDA doing today?", EARLIER[:2] + [{"role": "user", "content": "What is NVDA doing today?"}], "it names a ticker already"),
    ("why did it fall this week?", [{"role": "user", "content": "why did it fall this week?"}], "there is nothing earlier"),
    ("why did it fall this week, and what does that say about the whole semiconductor industry and the chip supply chain in general?", EARLIER, "it is long enough to stand alone"),
])
def test_no_rewriting_call_when_it_cannot_help(monkeypatch, message, context, why) -> None:
    net = Net(route="NO")
    monkeypatch.setattr(v1, "_http", net)
    stub_research(monkeypatch)

    chat(monkeypatch, message, context=context)

    assert rewriter(net) == [], why


def test_a_question_that_stands_alone_is_left_as_asked(monkeypatch) -> None:
    net = Net(route="NO", rewrite="SAME")
    monkeypatch.setattr(v1, "_http", net)

    sent, _ = chat(monkeypatch, "What is an expense ratio?", context=EARLIER[:2] + [{"role": "user", "content": "What is an expense ratio?"}])

    assert len(rewriter(net)) == 1 and "question_in_full" not in context_of(sent) and "research" in context_of(sent)


@pytest.mark.parametrize("reply", ["SAME", "same.", "", "why did it fall this week?", "x " * 200])
def test_a_rewrite_that_changes_nothing_or_runs_away_is_ignored(monkeypatch, reply) -> None:
    monkeypatch.setattr(v1, "_http", Net(rewrite=reply))

    assert v1.standalone_question("why did it fall this week?", [v1.Message(role="user", content="Tell me about AAPL")]) is None


def test_a_failed_rewriting_call_leaves_the_question_as_asked(monkeypatch) -> None:
    class Down(Net):
        def post(self, url, **kwargs):
            raise RuntimeError("model down")

    monkeypatch.setattr(v1, "_http", Down(route="NO"))

    sent, text = chat(monkeypatch, "why did it fall this week?", context=EARLIER)

    assert "question_in_full" not in context_of(sent) and '"type": "error"' not in text


def test_the_prompts_tell_the_model_to_use_earlier_messages_and_to_start_with_the_answer() -> None:
    assert "short follow-up" in v1._CHAT_GENERAL_RULES and "never refuse it as off-topic" in v1._CHAT_GENERAL_RULES and "Ask which stock, coin or topic they mean" in v1._CHAT_GENERAL_RULES
    assert "start with the answer itself" in v1._CHAT_GENERAL_RULES and "question_in_full" in v1._CHAT_WEB_RULES
