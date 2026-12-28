"""Web search for chat: pages are found by SearXNG, fetched only when public and allowed by robots.txt,
read by Trafilatura (or Crawl4AI when a page needs JavaScript), and every page is either returned with
its source or listed as skipped with the reason."""

import httpx
import pytest
from fastapi.testclient import TestClient

from scraper_analysis import config
from scraper_analysis.api import app
from scraper_analysis.sources import web
from scraper_analysis.sources.base import SourceUnavailableError

ARTICLE = "<html><head><title>Rates held</title></head><body><article><h1>Rates held</h1><p>" + (
    "The central bank left its benchmark rate unchanged on Wednesday and said it expects inflation to ease. " * 6
) + "</p></article></body></html>"
SHELL = "<html><head><title>App</title></head><body><div id='root'></div><script>load()</script></body></html>"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for cache in (web._results, web._robots):
        cache.clear()
    web._searches.clear()
    monkeypatch.setattr(web, "is_public", lambda host: not host.startswith(("internal", "localhost", "10.")))
    yield
    for cache in (web._results, web._robots):
        cache.clear()
    web._searches.clear()


def site(pages=None, robots=None, search=None, browser=None):
    """A fake internet: SearXNG at searx.test, Crawl4AI at browser.test, and the given pages."""
    pages, seen = pages or {}, []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        if request.url.host == "searx.test":
            return httpx.Response(200, json={"results": [{"title": u, "url": u, "content": "snippet"} for u in (search or list(pages))]})
        if request.url.host == "browser.test":
            assert request.headers["authorization"] == "Bearer secret-token"
            return httpx.Response(200, json={"markdown": browser or ""})
        if request.url.path == "/robots.txt":
            body = (robots or {}).get(request.url.host)
            if isinstance(body, httpx.Response):
                return body
            return httpx.Response(200, text=body) if body is not None else httpx.Response(404)
        page = pages.get(url)
        if page is None:
            return httpx.Response(404)
        if isinstance(page, httpx.Response):
            return page
        return httpx.Response(200, text=page, headers={"content-type": "text/html; charset=utf-8"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    client.seen = seen
    return client


def run(client, query="what did the central bank do", browser=""):
    return web.research(query, client, "http://searx.test", browser, 500, "secret-token")


def test_pages_are_found_read_and_returned_with_their_source() -> None:
    client = site({"https://news.test/a": ARTICLE, "https://other.test/b": ARTICLE})

    result = run(client)

    assert [p["url"] for p in result["results"]] == ["https://news.test/a", "https://other.test/b"]
    first = result["results"][0]
    assert first["title"] == "Rates held" and first["site"] == "news.test" and first["read_by"] == "page"
    assert "left its benchmark rate unchanged" in first["text"] and len(first["text"]) <= web.MAX_TEXT
    assert result["skipped"] == [] and "not Folio research" in result["note"]


def test_at_most_three_pages_are_returned_and_one_per_site() -> None:
    urls = [f"https://s{i}.test/p" for i in range(6)] + ["https://s0.test/second"]
    client = site({u: ARTICLE for u in urls})

    result = run(client)

    assert len(result["results"]) == web.PAGES
    assert len({p["site"] for p in result["results"]}) == web.PAGES


def test_robots_txt_is_read_first_and_a_disallowed_page_is_never_fetched() -> None:
    client = site({"https://news.test/a": ARTICLE, "https://ok.test/b": ARTICLE}, robots={"news.test": "User-agent: *\nDisallow: /a"})

    result = run(client)

    assert [p["url"] for p in result["results"]] == ["https://ok.test/b"]
    assert result["skipped"] == [{"url": "https://news.test/a", "skipped": "the site's robots.txt does not allow it"}]
    assert "https://news.test/a" not in client.seen


def test_robots_errors_follow_rfc_9309_a_missing_file_allows_and_a_broken_one_forbids() -> None:
    gone = site({"https://news.test/a": ARTICLE})  # no robots.txt: 404
    assert [p["url"] for p in run(gone)["results"]] == ["https://news.test/a"]

    web._results.clear(), web._robots.clear()
    broken = site({"https://news.test/a": ARTICLE}, robots={"news.test": httpx.Response(503)})
    result = run(broken)
    assert result["results"] == [] and result["skipped"][0]["skipped"] == "the site's robots.txt does not allow it"


def test_private_and_odd_addresses_are_skipped_before_any_request() -> None:
    urls = ["http://internal.test/admin", "http://10.0.0.5/x", "https://user:pw@news.test/a", "https://news.test:8443/a", "ftp://news.test/a"]
    client = site({}, search=urls)

    result = run(client)

    assert result["results"] == []
    assert {s["skipped"] for s in result["skipped"]} <= {"not a public address", "not a web address", "unusual port"}
    assert [u for u in client.seen if "searx" not in u] == []


def test_a_redirect_to_a_private_address_is_stopped_and_a_chain_is_bounded() -> None:
    hop = lambda to: httpx.Response(302, headers={"location": to})
    client = site({
        "https://news.test/a": hop("http://internal.test/secret"),
        "https://loop.test/a": hop("https://loop.test/a"),
    })

    result = run(client)

    assert result["results"] == []
    assert {s["skipped"] for s in result["skipped"]} == {"not a public address", "too many redirects"}
    assert "http://internal.test/secret" not in client.seen


def test_a_compressed_page_is_decoded_once() -> None:
    import gzip

    packed = httpx.Response(200, content=gzip.compress(ARTICLE.encode()), headers={"content-type": "text/html", "content-encoding": "gzip"})
    client = site({"https://news.test/a": packed})

    result = run(client)

    assert [p["url"] for p in result["results"]] == ["https://news.test/a"] and result["skipped"] == []


def test_files_that_are_not_text_and_huge_pages_are_skipped() -> None:
    client = site({
        "https://a.test/x.pdf": httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"}),
        "https://b.test/big": httpx.Response(200, content=b"x" * (web.MAX_BYTES + 1), headers={"content-type": "text/html"}),
        "https://c.test/ok": ARTICLE,
    })

    result = run(client)

    assert [p["url"] for p in result["results"]] == ["https://c.test/ok"]
    assert {s["skipped"] for s in result["skipped"]} == {"not a text page", "page too large"}


def test_a_page_with_no_text_goes_to_the_browser_when_there_is_one_and_is_skipped_when_not() -> None:
    client = site({"https://app.test/a": SHELL}, browser="Interest rates were left unchanged. " * 12)

    result = run(client, browser="http://browser.test")
    assert result["results"][0]["read_by"] == "browser" and "left unchanged" in result["results"][0]["text"]

    web._results.clear()
    result = run(site({"https://app.test/a": SHELL}))
    assert result["results"] == [] and result["skipped"][0]["skipped"] == "no article text on the page"


def test_a_browser_that_is_down_or_answers_with_nothing_leaves_the_page_skipped() -> None:
    def down(request):
        if request.url.host == "browser.test":
            raise httpx.ConnectError("refused")
        return site({"https://app.test/a": SHELL}).send(request)

    assert web.browser_text(httpx.Client(transport=httpx.MockTransport(down)), "http://browser.test", "https://app.test/a") == ""
    assert run(site({"https://app.test/a": SHELL}, browser=""), browser="http://browser.test")["results"] == []


def test_a_search_is_remembered_an_hour_and_capped_per_day() -> None:
    client = site({"https://news.test/a": ARTICLE})
    first = run(client)
    searched = len([u for u in client.seen if "searx" in u])
    assert run(client) is first and len([u for u in client.seen if "searx" in u]) == searched

    for n in range(2):
        web.research(f"another question {n}", client, "http://searx.test", "", 3, "t")
    with pytest.raises(SourceUnavailableError, match="daily web search limit"):
        web.research("one more question", client, "http://searx.test", "", 3, "t")


def test_searxng_down_or_unset_is_an_outage_not_an_empty_answer() -> None:
    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(SourceUnavailableError):
        web.research("anything at all", httpx.Client(transport=httpx.MockTransport(down)), "http://searx.test")
    with pytest.raises(SourceUnavailableError, match="not set up"):
        web.research("anything at all", site(), "")


def test_the_route_is_off_until_searxng_is_set_and_reports_an_outage_as_503(monkeypatch) -> None:
    client = TestClient(app)
    assert client.get("/web-search?q=rate+decision").status_code == 404
    assert client.get("/web-search?q=ab").status_code == 422  # too short

    monkeypatch.setattr(config, "_settings", config.Settings(database_url=None, searxng_url="http://searx.test"))
    monkeypatch.setattr(web, "research", lambda *a, **k: (_ for _ in ()).throw(SourceUnavailableError("down at http://x?api_key=abc")))
    down = client.get("/web-search?q=rate+decision")
    assert down.status_code == 503 and "abc" not in down.text


def test_robots_txt_is_honoured_whatever_content_type_it_is_served_with() -> None:
    odd = httpx.Response(200, content=b"User-agent: *\nDisallow: /a", headers={"content-type": "application/octet-stream"})
    client = site({"https://news.test/a": ARTICLE}, robots={"news.test": odd})

    result = run(client)

    assert result["results"] == [] and result["skipped"][0]["skipped"] == "the site's robots.txt does not allow it"
    assert "https://news.test/a" not in client.seen


def test_a_redirect_to_another_site_is_checked_against_that_sites_robots_txt() -> None:
    hop = httpx.Response(302, headers={"location": "https://other.test/private/article"})
    client = site({"https://news.test/a": hop, "https://other.test/private/article": ARTICLE}, robots={"other.test": "User-agent: *\nDisallow: /private"})

    result = run(client)

    assert result["results"] == [] and result["skipped"][0]["skipped"] == "the site's robots.txt does not allow it"
    assert "https://other.test/private/article" not in client.seen


def test_a_question_has_one_deadline_and_nothing_is_fetched_after_it(monkeypatch) -> None:
    monkeypatch.setattr(web, "QUESTION_SECONDS", -1)
    client = site({"https://news.test/a": ARTICLE})

    result = run(client)

    assert result["results"] == [] and {s["skipped"] for s in result["skipped"]} == {"took too long"}
    assert "https://news.test/a" not in client.seen


def test_a_page_that_drips_in_past_the_deadline_is_dropped(monkeypatch) -> None:
    clock = iter([0.0, 99.0])  # on time at the request, late at the first chunk
    monkeypatch.setattr(web.time, "monotonic", lambda: next(clock, 99.0))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 10, headers={"content-type": "text/html"})))

    with pytest.raises(web.Skip, match="took too long"):
        web._send(client, "https://news.test/a", deadline=10.0)


def test_the_connection_goes_to_the_address_that_was_checked_with_the_sites_own_name(monkeypatch) -> None:
    seen = []

    class Inner(httpx.BaseTransport):
        def handle_request(self, request):
            seen.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
            return httpx.Response(200, request=request)

    monkeypatch.setattr(web.socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    client = httpx.Client(transport=web.PinnedTransport(Inner()))

    client.get("https://news.test/a")

    assert seen == [("93.184.216.34", "news.test", "news.test")]  # connect to the address, but speak as the site


def test_the_pinned_transport_refuses_private_names_and_literals(monkeypatch) -> None:
    class Inner(httpx.BaseTransport):
        def handle_request(self, request):
            raise AssertionError("connected to a private address")

    client = httpx.Client(transport=web.PinnedTransport(Inner()))
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("10.0.0.5", 0))])
    for url in ("https://rebound.test/a", "http://127.0.0.1/a", "http://[::1]/a", "http://169.254.169.254/latest"):
        with pytest.raises(web.Skip, match="not a public address"):
            client.get(url)

    monkeypatch.setattr(web.socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("10.0.0.5", 0))])
    with pytest.raises(web.Skip):  # one private answer among public ones is enough to refuse
        client.get("https://mixed.test/a")
