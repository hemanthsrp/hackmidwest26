"""Chat answers may only link to the sources they were given.

The prompt asks the model to copy record URLs, but a model can still invent one, so every
answer passes through here before the user sees it: a link whose URL was not in the
supplied research loses its URL and keeps its text.
"""

import re
from collections.abc import Iterable
from urllib.parse import urlsplit

REMOVED = "(link removed)"
_URL_LIMIT = 500  # a longer one costs prompt space and is unlikely to be copied exactly

# Bounded, so a stray "[" never holds back a stream for long. One level of nested brackets.
_LABEL = r"!?\[((?:[^\[\]\n]|\[[^\[\]\n]{0,300}\]){0,300})"
_URL_BODY = r"(?:[^\s()<>\[\]\"`|]|\([^\s()<>]*\))"
_LINK = re.compile(_LABEL + r"\]\(\s*<?(" + _URL_BODY + r"*)>?(?:\s+[\"'][^\n)]*)?\s*\)")
_BARE = re.compile(
    r"<?((?:[a-z][a-z0-9+.-]*://|www\.)" + _URL_BODY + r"+"
    r"|(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}/" + _URL_BODY + r"+)>?",
    re.I,
)
# The end of a stream so far that may still become a link: an open label, or an open target.
_UNFINISHED = re.compile(_LABEL + r"(?:\[[^\[\]\n]{0,300}|\](?:\([^\n)]{0,1000})?)?\Z")


def _encode(url: str) -> str:
    """Percent-encode the characters that would end a Markdown link or start emphasis."""
    return re.sub(r"[()*`|<>\"\[\]\\]", lambda m: f"%{ord(m.group()):02X}", url)


def source_link(value) -> str | None:
    """A record's URL as the model is shown it, or None when it cannot be linked."""
    if not isinstance(value, str) or len(value) > _URL_LIMIT or re.search(r"[\s\x00-\x1f]", value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    return _encode(value) if parts.scheme in {"http", "https"} and parts.hostname else None


def context_links(research: Iterable[dict]) -> set[str]:
    """Every record URL in the research context sent to the model."""
    return {
        record["url"]
        for stock in research
        for record in [*stock.get("evidence", []), *stock.get("matches", [])]
        if record.get("url")
    }


def clean_links(text: str, allowed: set[str]) -> str:
    """`text` with every URL that is not in `allowed` removed."""

    def bare(match):
        url = match.group(1)
        core = url.rstrip(".,;:!?'’”…*_")
        for candidate in (url, core):
            if _encode(candidate) in allowed:
                return _encode(candidate) + url[len(candidate):]
        return REMOVED + url[len(core):]

    out, end = [], 0
    for match in _LINK.finditer(text):
        out.append(_BARE.sub(bare, text[end:match.start()]))
        label = _BARE.sub(bare, _LINK.sub(r"\1", match.group(1)))
        url = _encode(match.group(2))
        out.append(f"[{label}]({url})" if url in allowed and label.strip() else label)
        end = match.end()
    out.append(_BARE.sub(bare, text[end:]))
    return "".join(out)


class LinkFilter:
    """clean_links for an answer that arrives in pieces: text that may still turn into a
    link is held back until it is complete, so an invented URL is never sent."""

    def __init__(self, allowed: set[str]) -> None:
        self._allowed = allowed
        self._held = ""

    def feed(self, text: str) -> str:
        self._held += text
        words = self._held.split()
        # The last word may be a URL still arriving, unless a space already ended it.
        cut = len(self._held) - (len(words[-1]) if words and not self._held[-1].isspace() else 0)
        unfinished = _UNFINISHED.search(self._held)
        if unfinished:
            cut = min(cut, unfinished.start())
        # A finished link can contain a space, so never cut inside one.
        for link in _LINK.finditer(self._held):
            if link.start() < cut < link.end():
                cut = link.start()
        ready, self._held = self._held[:cut], self._held[cut:]
        return clean_links(ready, self._allowed)

    def finish(self) -> str:
        ready, self._held = self._held, ""
        return clean_links(ready, self._allowed)
