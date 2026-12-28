"""A chat answer can only link to the URLs of the research it was given."""

import json
import random

import pytest
from fastapi.testclient import TestClient

from research_api import v1
from research_api.app import app
from research_api.chat_links import REMOVED, LinkFilter, clean_links, source_link
from test_v1 import database, headers  # noqa: F401  (auth helpers and DB fixture)

REAL = "https://www.sec.gov/Archives/form4.htm"
MATCH = "https://news.test/apple?id=7&x=1"
ALLOWED = {REAL, MATCH}


@pytest.mark.parametrize(
    "text, expected",
    [
        (f"See [Form 4]({REAL}).", f"See [Form 4]({REAL})."),
        ("See [Form 4](https://example.com/form4).", "See Form 4."),
        ("**[Form 4](https://example.com/a)**", "**Form 4**"),
        ("[Files [8-K]](https://example.com/a)", "Files [8-K]"),
        ('[a](https://example.com "Apple news")', "a"),
        ("![chart](https://example.com/c.png)", "chart"),
        ("[a](example.com/x) [b](javascript:alert(1)) [c](//example.com)", "a b c"),
        # A real URL with anything added or changed is an invented one.
        (f"[a]({REAL}?utm=1) [b]({REAL[:-1]})", "a b"),
        (f"[https://example.com/a]({REAL})", f"[{REMOVED}]({REAL})"),
        (f"Source: {REAL}.", f"Source: {REAL}."),
        ("Source: https://example.com/a.", f"Source: {REMOVED}."),
        ("(HTTPS://EXAMPLE.COM/a)", f"({REMOVED})"),
        ("<https://example.com/a>, www.example.com", f"{REMOVED}, {REMOVED}"),
        ("at example.com/apple-news today", f"at {REMOVED} today"),
        ("[1]: https://example.com/a", f"[1]: {REMOVED}"),
        ("[unclosed](https://example.com/a", f"[unclosed]({REMOVED}"),
    ],
)
def test_only_supplied_urls_survive(text, expected) -> None:
    assert clean_links(text, ALLOWED) == expected


def test_ordinary_text_is_untouched() -> None:
    text = "Amazon.com [AMZN] fell 3.5% and/or 10-K/A, U.S./China; P/E 21.8 (up [a lot]) *today* e.g. this.\n- `x`"
    assert clean_links(text, set()) == text


def test_a_source_url_is_shown_only_when_it_can_be_linked() -> None:
    assert source_link(MATCH) == MATCH
    assert source_link("https://en.test/wiki/A_(b)*") == "https://en.test/wiki/A_%28b%29%2A"
    for bad in (None, 7, "", "javascript:alert(1)", "ftp://x.test/a", "https://", "https://x.test/a b", "https://[x", "https://x.test/" + "a" * 500):
        assert source_link(bad) is None


def test_a_url_with_brackets_still_matches_when_the_model_decodes_it() -> None:
    allowed = {source_link("https://en.test/wiki/A_(b)")}
    assert clean_links("[t](https://en.test/wiki/A_(b))", allowed) == "[t](https://en.test/wiki/A_%28b%29)"


def test_a_stream_gives_the_same_answer_however_it_is_cut() -> None:
    pieces = [
        "[Form 4](%s)" % REAL, "[Fake story](https://example.com/a)", '[t](https://example.com "a b")', REAL, MATCH,
        "https://example.com/x", "<https://example.com>", "[AMZN]", "[", "]", "(", ")", "![i](x.test/y)", " ", " ", "\n",
        "rose 3%", "**", ".", "!", "[a [b] c](https://example.com)", "www.example.com", "example.com/a", "a" * 40, "[" + "word " * 80,
    ]
    rng = random.Random(1)
    for _ in range(3000):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 8)))
        links, out, rest = LinkFilter(ALLOWED), [], text
        while rest:
            size = rng.randint(1, 12)
            out.append(links.feed(rest[:size]))
            rest = rest[size:]
            assert "example.com" not in "".join(out)
        out.append(links.finish())
        assert "".join(out) == clean_links(text, ALLOWED), text
        assert "example.com" not in "".join(out)


def test_a_stream_is_not_held_back_by_plain_text() -> None:
    links = LinkFilter(set())
    assert links.feed("Apple rose ") == "Apple rose "
    assert links.feed("on [strong") == "on "
    assert links.feed(" sales] today ") == "[strong sales] today "


@pytest.fixture
def research(monkeypatch):
    record = {"id": "e1", "title": "Insider sold", "source_name": "SEC EDGAR", "source_url": REAL}
    match = {"id": "m1", "title": "Apple news", "source_name": "Finnhub", "source_url": MATCH}
    monkeypatch.setattr(v1, "assess_cached", lambda symbol: {"symbol": symbol, "evidence": [record, {"id": "e2", "title": "No link"}], "signals": [], "assessment": {"label": "hold"}})
    monkeypatch.setattr(v1, "chat_matches", lambda symbol, question: [match])
    monkeypatch.setattr(v1, "fundamentals", lambda symbol: None)
    monkeypatch.setattr(v1.InferenceSettings, "from_environ", lambda _: type("S", (), {"base_url": "http://x", "api_key": "k", "chat_model": "m"})())


def _stream(monkeypatch, chunks, message="How is Apple doing?", context=()):
    sent = {}

    class Stream:
        is_success = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_lines(self):
            for chunk in chunks:
                yield "data: " + json.dumps({"choices": [{"delta": {"content": chunk}}]})
            yield "data: [DONE]"

    def stream(method, url, **kwargs):
        sent.update(kwargs["json"])
        return Stream()

    monkeypatch.setattr(v1.httpx, "stream", stream)
    response = TestClient(app).post("/v1/chat/stream", headers=headers(), json={"message": message, "context": list(context), "preferences": {}})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "done"
    return sent["messages"][0]["content"], "".join(e.get("content", "") for e in events)


def test_the_model_is_given_the_url_and_source_of_each_record(monkeypatch, research) -> None:
    prompt, _ = _stream(monkeypatch, ["ok"])
    stock = json.loads(prompt.split("Context: ", 1)[1])["research"][0]

    assert [(r["url"], r["source"]) for r in stock["evidence"]] == [(REAL, "SEC EDGAR"), (None, None)]
    assert [(r["url"], r["source"]) for r in stock["matches"]] == [(MATCH, "Finnhub")]
    assert "copying the url of its record exactly" in prompt


def test_the_streamed_answer_links_only_to_the_supplied_records(monkeypatch, research) -> None:
    chunks = ["Read [Insider", f" sold]({REAL[:20]}", f"{REAL[20:]}), [Apple news]({MATCH}) and [More](https://exam", "ple.com/more). Also https://", "example.com/x"]
    _, answer = _stream(monkeypatch, chunks)

    assert answer == f"Read [Insider sold]({REAL}), [Apple news]({MATCH}) and More. Also {REMOVED}"


def test_a_url_from_the_user_or_an_earlier_answer_is_not_a_source(monkeypatch, research) -> None:
    earlier = [{"role": "assistant", "content": "[a](https://example.com/old)"}]
    _, answer = _stream(monkeypatch, ["[a](https://example.com/old) [b](https://example.com/mine)"], "Apple: is https://example.com/mine right?", earlier)

    assert answer == "a b"


def test_the_non_streaming_answer_is_held_to_the_same_rule(monkeypatch, research) -> None:
    body = {"choices": [{"message": {"content": f"[a]({REAL}) [b](https://example.com/b)"}}]}
    monkeypatch.setattr(v1.httpx, "post", lambda *args, **kwargs: v1.httpx.Response(200, json=body))
    response = TestClient(app).post("/v1/chat/turn", headers=headers(), json={"message": "How is Apple doing?", "preferences": {}})

    assert response.json()["reply"] == f"[a]({REAL}) b"
