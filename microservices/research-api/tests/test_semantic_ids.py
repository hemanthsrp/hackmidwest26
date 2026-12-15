import decision_maker
import pytest

from research_api import assessment


@pytest.fixture(autouse=True)
def fresh_state():
    assessment.reset()
    yield
    assessment.reset()


def _configure(monkeypatch):
    for name, value in {
        "DATABASE_URL": "postgresql://example/db?sslmode=require",
        "OPENAI_BASE_URL": "https://inference.example/v1",
        "OPENAI_API_KEY": "k",
        "CHAT_MODEL": "chat",
        "EMBEDDING_MODEL": "embed",
    }.items():
        monkeypatch.setenv(name, value)


def test_no_semantic_search_without_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert assessment.semantic_ids("AAPL", "insiders?", 5) is None


def test_no_semantic_search_without_the_inference_settings(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.delenv("EMBEDDING_MODEL")
    assert assessment.semantic_ids("AAPL", "insiders?", 5) is None


def test_one_question_about_several_stocks_is_embedded_once(monkeypatch):
    _configure(monkeypatch)
    asked = []

    class Client:
        def __init__(self, *args):
            pass

        def embedding(self, text):
            asked.append(text)
            return {"data": [{"embedding": [0.1, 0.2]}]}

    class Source:
        def __init__(self, url, embedder):
            self._embedder = embedder

        def search(self, symbol, question, limit):
            self._embedder(question)
            return [f"{symbol}-1"]

    monkeypatch.setattr(assessment, "AkamaiInferenceClient", Client)
    monkeypatch.setattr(decision_maker, "PgEvidenceSource", Source)

    assert assessment.semantic_ids("AAPL", "what are insiders doing?", 5) == ["AAPL-1"]
    assert assessment.semantic_ids("MSFT", "what are insiders doing?", 5) == ["MSFT-1"]
    assert asked == ["what are insiders doing?"]
