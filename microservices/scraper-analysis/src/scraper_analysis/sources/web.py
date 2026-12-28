"""Web pages that answer a question Folio's own data cannot: SearXNG finds them, Trafilatura reads them.

SearXNG (an open-source search front end, run as its own container) lists pages for a question. Each of
the top few is fetched politely and its article text pulled out by Trafilatura. A page that holds no text
without JavaScript is handed to Crawl4AI, a headless browser run as its own container, when one is set.
The chat model answers only from those excerpts and cites each page.

LICENCE: SearXNG gets its results by querying other search engines, whose terms do not allow that for a
public site. This is a closed test until a licensed search API replaces `search()` (docs/COMPLIANCE.md).

Rules every fetch follows:
- only http and https on the ordinary ports, and only to public addresses: the address is resolved and
  checked before the request and again at every redirect, so a page cannot point Folio at its own network;
- the site's robots.txt is read first and a disallowed page is skipped, never fetched;
- a plain browser-less User-Agent that names Folio and nothing about the operator;
- at most 1.5 MB and 8 seconds a page; pages that are not text are skipped;
- Crawl4AI's stealth and bot-evasion modes are not used.

Not covered: PDFs and other files, pages behind a login, results in languages other than the question's,
and anything a site's robots.txt or a block page refuses. A skipped page is listed with the reason.
"""

import ipaddress
import json
import socket
import threading
import time
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura

from .base import SourceUnavailableError, sanitize_error

SOURCE = "SearXNG and Trafilatura"
NOTE = "Excerpts from web pages found for this question. They are not Folio research and may be wrong or out of date."
USER_AGENT = "FolioResearchBot/1.0 (+reads public pages for a research assistant; honours robots.txt)"
PAGES = 3  # pages read per question
MAX_BYTES = 1_500_000
PAGE_SECONDS = 8
MAX_TEXT = 2500  # characters of one page given to the model
MIN_TEXT = 200  # less than this and the page is treated as needing JavaScript
MAX_REDIRECTS = 3
RESULT_TTL = 3600
ROBOTS_TTL = 3600
MAX_CACHED = 200
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

_lock = threading.Lock()
_results: dict[str, tuple[float, dict]] = {}
_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
_searches: list[float] = []  # when each uncached search ran, for the daily cap


class Skip(Exception):
    """A page that is not read, with the reason shown in the answer."""


def is_public(host: str) -> bool:
    """Whether every address the name resolves to is a public one."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (socket.gaierror, UnicodeError):
        return False
    try:
        return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses)
    except ValueError:
        return False


def check_url(url: str) -> str:
    """The url, or Skip when it is not an ordinary public web address.
    shortcut: the name is resolved here and again by httpx when it connects, so a DNS server that answers
    differently the second time (rebinding) could slip a private address past; pin the checked address to
    the connection (a custom httpx transport) if pages from untrusted sites start being read."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise Skip("not a web address") from exc
    if len(url) > 500 or parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise Skip("not a web address")
    if port not in (None, 80, 443):
        raise Skip("unusual port")
    if not is_public(parts.hostname):
        raise Skip("not a public address")
    return url


def _send(client: httpx.Client, url: str) -> httpx.Response:
    """GET with the size and time limits, following at most three redirects and checking each one."""
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        with client.stream("GET", url, headers={"User-Agent": USER_AGENT}, timeout=PAGE_SECONDS, follow_redirects=False) as response:
            if response.is_redirect and (target := response.headers.get("location")):
                url = urljoin(url, target)
                continue
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            body, size = [], 0
            if response.is_success and kind in TEXT_TYPES:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise Skip("page too large")
                    body.append(chunk)
            # The bytes are already decoded, so the encoding headers must not be applied to them again.
            headers = {k: v for k, v in response.headers.items() if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}}
            return httpx.Response(response.status_code, headers=headers, content=b"".join(body), request=httpx.Request("GET", url))
    raise Skip("too many redirects")


def robots_allow(client: httpx.Client, url: str) -> bool:
    """Whether robots.txt lets us read the url. A missing file (4xx) allows everything and an error
    reading it (5xx or no answer) allows nothing, as RFC 9309 says."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    hit = _robots.get(origin)
    if not hit or hit[0] < time.monotonic():
        parser = None
        try:
            answer = _send(client, origin + "/robots.txt")
            if answer.status_code >= 500:
                parser = urllib.robotparser.RobotFileParser()
                parser.disallow_all = True
            elif answer.is_success:
                parser = urllib.robotparser.RobotFileParser()
                parser.parse(answer.text.splitlines())
        except (httpx.HTTPError, Skip):
            parser = urllib.robotparser.RobotFileParser()
            parser.disallow_all = True
        with _lock:
            if len(_robots) >= MAX_CACHED:
                _robots.clear()
            hit = _robots[origin] = (time.monotonic() + ROBOTS_TTL, parser)
    return hit[1] is None or hit[1].can_fetch(USER_AGENT, url)


def extract(html: str, url: str) -> dict | None:
    """Title, date and text of an article page, or None when it holds no article text."""
    raw = trafilatura.extract(html, url=url, output_format="json", with_metadata=True, include_comments=False, include_tables=False)
    try:
        found = json.loads(raw) if raw else {}
    except ValueError:
        return None
    text = " ".join(str(found.get("text") or "").split())
    return {"title": found.get("title"), "published": found.get("date"), "text": text} if text else None


def browser_text(client: httpx.Client, browser: str, url: str, token: str = "") -> str:
    """The page as Crawl4AI's headless browser sees it, as plain text; "" when it cannot read it.
    Crawl4AI also refuses private addresses itself, and wants its API token."""
    try:
        answer = client.post(f"{browser.rstrip('/')}/md", json={"url": url, "f": "fit"}, headers={"Authorization": f"Bearer {token}"}, timeout=40)
        answer.raise_for_status()
        markdown = answer.json().get("markdown")
    except (httpx.HTTPError, ValueError, AttributeError):
        return ""
    return " ".join(markdown.split()) if isinstance(markdown, str) else ""


def read_page(client: httpx.Client, result: dict, browser: str = "", token: str = "") -> dict:
    """One search result with its text, or `{"url", "skipped": reason}`."""
    url = result["url"]
    try:
        check_url(url)
        if not robots_allow(client, url):
            raise Skip("the site's robots.txt does not allow it")
        answer = _send(client, url)
        if not answer.is_success:
            raise Skip(f"the site answered {answer.status_code}")
        if not answer.content:
            raise Skip("not a text page")
        page, how = extract(answer.text, url), "page"
        if (not page or len(page["text"]) < MIN_TEXT) and browser:
            text = browser_text(client, browser, str(answer.request.url), token)
            if len(text) > len(page["text"] if page else ""):
                page, how = {"title": (page or {}).get("title") or result.get("title"), "published": (page or {}).get("published"), "text": text}, "browser"
        if not page or len(page["text"]) < MIN_TEXT:
            raise Skip("no article text on the page")
    except Skip as skip:
        return {"url": url, "skipped": str(skip)}
    except (httpx.HTTPError, ValueError) as exc:
        return {"url": url, "skipped": "could not be fetched: " + type(exc).__name__}
    return {
        "title": page["title"] or result.get("title") or urlsplit(url).hostname,
        "url": url,
        "site": urlsplit(url).hostname,
        "published": page["published"],
        "text": page["text"][:MAX_TEXT],
        "read_by": how,
    }


def search(client: httpx.Client, searxng: str, query: str) -> list[dict]:
    """The pages SearXNG lists for the question: title, url and snippet, one per site, best first."""
    try:
        answer = client.get(f"{searxng.rstrip('/')}/search", params={"q": query, "format": "json", "safesearch": 1}, timeout=15)
        answer.raise_for_status()
        rows = answer.json().get("results", [])
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise SourceUnavailableError(sanitize_error(exc)) from exc
    out, sites = [], set()
    for row in rows if isinstance(rows, list) else []:
        url = row.get("url") if isinstance(row, dict) else None
        site = urlsplit(url).hostname if isinstance(url, str) and url.startswith(("http://", "https://")) else None
        if site and site not in sites:
            sites.add(site)
            out.append({"title": str(row.get("title") or "")[:200], "url": url, "snippet": str(row.get("content") or "")[:300]})
    return out


def _under_cap(per_day: int) -> bool:
    now = time.monotonic()
    with _lock:
        _searches[:] = [t for t in _searches if now - t < 86400]
        if len(_searches) >= per_day:
            return False
        _searches.append(now)
        return True


def research(query: str, client: httpx.Client, searxng: str, browser: str = "", per_day: int = 500, token: str = "") -> dict:
    """Pages found and read for the question. Remembered an hour; at most `per_day` uncached searches a
    day across everyone (shortcut: per process, share it through the database with several replicas)."""
    text = " ".join(query.split())[:200]
    if not searxng:
        raise SourceUnavailableError("web search is not set up")
    key = text.lower()
    hit = _results.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    if not _under_cap(per_day):
        raise SourceUnavailableError("the daily web search limit has been reached")
    found = search(client, searxng, text)
    with ThreadPoolExecutor(max_workers=PAGES) as pool:
        # Spare candidates: many news sites refuse robots, so a few are expected to be skipped.
        read = list(pool.map(lambda r: read_page(client, r, browser, token), found[: PAGES + 4]))
    pages = [p for p in read if "text" in p][:PAGES]
    result = {
        "query": text, "results": pages, "skipped": [p for p in read if "skipped" in p],
        "source": SOURCE, "note": NOTE,
    }
    with _lock:
        if len(_results) >= MAX_CACHED:
            _results.clear()
        _results[key] = (time.monotonic() + RESULT_TTL, result)
    return result
