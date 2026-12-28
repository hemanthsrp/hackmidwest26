"""Chat answers about coins from live market figures: which words name a coin, that a coin is
never treated as a stock to ingest, and that chat still answers when the figures are missing."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from research_api import assessment, v1
from research_api.app import app
from test_chat_new_symbols import _chat
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)

COINS = [{"symbol": s, "name": n} for s, n in (
    ("BTC", "Bitcoin"), ("ETH", "Ethereum"), ("SOL", "Solana"), ("LINK", "Chainlink"), ("NEAR", "NEAR Protocol"), ("XLM", "Stellar"), ("QNT", "Quant"), ("HYPE", "Hyperliquid"), ("UNI", "Uniswap"),
    ("BCH", "Bitcoin Cash"), ("CC", "Canton Network"), ("TRX", "TRON"))]
BTC = {
    "symbol": "BTC", "listed": True, "kind": "crypto", "name": "Bitcoin", "source": "CoinGecko", "as_of": "2026-12-26", "derived": ["The price is 60.9% below its all-time high of $126,173.18 (2025-10-06)"],
    "facts": [{"item": "Price (US dollars)", "period": "as of 2026-12-26 08:11 UTC", "value": "$49,286.69", "tag": "price", "form": "CoinGecko", "filed": "2026-12-26"}],
}


class Scraper:
    def __init__(self, coins=COINS, bodies=None, fail=False):
        self.coins, self.bodies, self.fail, self.urls = coins, bodies if bodies is not None else {"BTC": BTC}, fail, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if self.fail:
            raise httpx.ConnectError("no route")
        if url.endswith("/crypto"):
            return httpx.Response(200, json={"coins": self.coins}, request=httpx.Request("GET", url))
        symbol = url.rsplit("/", 1)[1]
        return httpx.Response(200, json=self.bodies.get(symbol, {"symbol": symbol, "listed": False, "facts": []}), request=httpx.Request("GET", url))


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setenv("SCRAPER_API_URL", "http://scraper.test")
    for cache in (v1._crypto_cache, v1._fundamentals_cache, v1._listed_cache):
        cache.clear()
    v1._coins_cache = None
    yield
    v1._coins_cache = None
    v1._crypto_cache.clear()


def test_a_coin_is_named_by_its_ticker_in_capitals_or_after_a_dollar_sign_or_by_its_name_in_any_case(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())

    assert v1.chat_crypto("How is BTC doing?") == ["BTC"]
    assert v1.chat_crypto("what about $sol") == ["SOL"]
    assert v1.chat_crypto("is bitcoin a good hedge, or ETHEREUM?") == ["BTC", "ETH"]  # in the order they were written
    assert v1.chat_crypto("btc and sol") == []  # lower-case tickers are just letters
    assert v1.chat_crypto("tell me about Bitcoin Cash") == ["BCH"]  # not also bitcoin
    assert v1.chat_crypto("BTC ETH SOL TRX") == ["BTC", "ETH", "SOL"]  # at most three


def test_coin_tickers_that_are_also_words_need_a_dollar_sign(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())

    assert v1.chat_crypto("CC me, the LINK is NEAR the top") == []
    assert v1.chat_crypto("what is $link at") == ["LINK"]
    assert v1.chat_crypto("tell me about Chainlink") == ["LINK"]


def test_no_coin_is_found_when_the_scraper_is_down_or_unset(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper(fail=True))
    assert v1.chat_crypto("How is BTC?") == []

    monkeypatch.delenv("SCRAPER_API_URL")
    assert v1.chat_crypto("How is BTC?") == []


def test_the_coin_list_is_remembered_and_a_failure_is_not(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)
    v1.chat_crypto("BTC"), v1.chat_crypto("ETH")
    assert scraper.urls == ["http://scraper.test/crypto"]

    v1._coins_cache = None
    down = Scraper(fail=True)
    monkeypatch.setattr(v1, "_http", down)
    v1.chat_crypto("BTC"), v1.chat_crypto("BTC")
    assert len(down.urls) == 2


def test_figures_are_trimmed_for_the_model_and_remembered_ten_minutes(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)

    first = v1.crypto_figures("BTC")

    assert first == {"name": "Bitcoin", "source": "CoinGecko", "as_of": "2026-12-26", "worked_out": BTC["derived"],
                     "figures": [{"item": "Price (US dollars)", "period": "as of 2026-12-26 08:11 UTC", "value": "$49,286.69"}]}
    assert v1.crypto_figures("BTC") == first and len(scraper.urls) == 1


def test_unknown_coin_is_remembered_and_an_unreachable_scraper_is_not(monkeypatch) -> None:
    scraper = Scraper()
    monkeypatch.setattr(v1, "_http", scraper)
    assert v1.crypto_figures("ZZZ") is None and v1.crypto_figures("ZZZ") is None and len(scraper.urls) == 1

    down = Scraper(fail=True)
    monkeypatch.setattr(v1, "_http", down)
    assert v1.crypto_figures("BTC") is None and v1.crypto_figures("BTC") is None and len(down.urls) == 2


def test_chat_puts_the_coin_figures_in_the_prompt_and_never_ingests_the_coin_as_a_stock(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())
    asked, ingested = [], []
    monkeypatch.setattr(v1, "sec_listed", lambda symbol: asked.append(symbol) or True)  # the SEC lists a BTC trust
    monkeypatch.setattr(assessment, "refresh_once", lambda symbol: ingested.append(symbol) or True)

    prompt = _chat(monkeypatch, "What is BTC at right now?")["messages"][0]["content"]
    context = prompt.split("Context: ", 1)[1]

    assert "$49,286.69" in context and "as of 2026-12-26 08:11 UTC" in context and '"crypto"' in context
    assert '"research": []' in context  # no stock evidence was invented
    assert "BTC" not in asked and ingested == []
    assert "never say why a price moved" in prompt


def test_a_question_naming_a_coin_and_a_stock_gets_both(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())

    context = _chat(monkeypatch, "Compare bitcoin with AAPL")["messages"][0]["content"].split("Context: ", 1)[1]

    assert '"crypto"' in context and '"symbol": "AAPL"' in context


def test_a_question_naming_a_coin_is_not_answered_from_the_portfolio() -> None:
    held = [{"symbol": "AAPL"}]
    assert v1.chat_symbols("What is bitcoin worth?", held, fallback=False) == []
    assert v1.chat_symbols("What is bitcoin worth?", held) == ["AAPL"]  # the old behaviour is kept for everything else


def test_with_no_coin_figures_and_no_stock_chat_says_there_is_not_enough_research(monkeypatch) -> None:
    class Stream:  # the model must not be called at all
        def __getattr__(self, name):
            raise AssertionError("the model was called")

    monkeypatch.setattr(v1, "_http", Scraper(bodies={}))
    monkeypatch.setattr(v1.httpx, "stream", Stream())
    response = TestClient(app).post("/v1/chat/stream", headers=headers(), json={"message": "What is BTC at?", "preferences": {}})

    assert response.status_code == 200 and "not enough live research" in response.text


def test_a_coin_question_is_not_padded_with_the_users_holdings(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())
    monkeypatch.setattr(v1, "portfolio", lambda uid: {"data": {"positions": [{"symbol": "AAPL"}]}})

    context = _chat(monkeypatch, "What is bitcoin worth?")["messages"][0]["content"].split("Context: ", 1)[1]
    assert '"crypto"' in context and '"symbol": "AAPL"' not in context

    context = _chat(monkeypatch, "What is the weather like?")["messages"][0]["content"].split("Context: ", 1)[1]
    assert '"symbol": "AAPL"' in context  # without a coin, holdings still answer a general question


def test_coin_names_that_are_ordinary_words_need_their_own_capital_or_the_ticker(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())

    assert v1.chat_crypto("how was the stellar quarter for the quant model?") == []
    assert v1.chat_crypto("Stellar looks cheap, Quant does not") == ["XLM", "QNT"]
    assert v1.chat_crypto("XLM and $qnt") == ["XLM", "QNT"]
    assert v1.chat_crypto("all the HYPE and UNI students") == []  # also tickers, but here just words
    assert v1.chat_crypto("tell me about hyperliquid and $uni") == ["HYPE", "UNI"]


def test_the_credit_for_the_data_provider_is_sent_with_the_answer_not_left_to_the_model(monkeypatch) -> None:
    monkeypatch.setattr(v1, "_http", Scraper())
    monkeypatch.setattr(v1.InferenceSettings, "from_environ", lambda _: type("S", (), {"base_url": "http://x", "api_key": "k", "chat_model": "m"})())

    class Stream:
        is_success = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            return iter(['data: {"choices":[{"delta":{"content":"ok"}}]}', "data: [DONE]"])

    monkeypatch.setattr(v1.httpx, "stream", lambda *a, **k: Stream())
    monkeypatch.setattr(v1, "assess_cached", lambda symbol: {"symbol": symbol, "evidence": [], "signals": [], "assessment": {"label": "hold"}})
    monkeypatch.setattr(v1, "chat_matches", lambda symbol, question: [])

    def done(message):
        text = TestClient(app).post("/v1/chat/stream", headers=headers(), json={"message": message, "preferences": {}}).text
        return json.loads(text.split("\n\n")[-2].removeprefix("data: "))

    assert done("What is BTC at?")["sources"] == ["CoinGecko"]
    assert done("How is AAPL doing?")["sources"] == []  # no coin, no credit


def test_a_hosted_stack_without_a_crypto_key_answers_coin_questions_without_figures_or_credit(monkeypatch) -> None:
    class NoKey(Scraper):
        def get(self, url, **kwargs):  # what the scraper returns when CRYPTO_REQUIRES_KEY is set and no key is
            self.urls.append(url)
            return httpx.Response(503, json={"detail": "Crypto data unavailable"}, request=httpx.Request("GET", url))

    scraper = NoKey()
    monkeypatch.setattr(v1, "_http", scraper)

    for message in ("What is the price of Bitcoin?", "How is $sol doing?"):
        sent = _chat(monkeypatch, message)
        system = sent["messages"][0]["content"]
        assert '"crypto"' not in system
        assert "No stock, sector or coin was recognised" in system  # told there is nothing to answer from
        assert "do not ask for a ticker" in system  # and not sent off to find a ticker for a coin
    assert not [u for u in scraper.urls if "/crypto/" in u]  # no coin figures were ever asked for
