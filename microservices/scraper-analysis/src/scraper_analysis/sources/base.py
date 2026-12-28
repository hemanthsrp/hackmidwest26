import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar, Literal

FIXTURES_DIR = Path(__file__).resolve().parents[3] / "fixtures"


class SourceUnavailableError(Exception):
    """Raised by an adapter when the live source cannot be reached or
    returns an unusable response. Callers should fall back to fixtures
    rather than let this propagate to the API layer."""


SourceStatus = Literal["live", "sample", "fallback", "unavailable"]

# Any URL's query string or userinfo can carry credentials (MarketAux puts
# api_token in the query; DATABASE_URL carries a password). Upstream error
# text routinely embeds the request URL (httpx: "Client error '401' for url
# 'https://...?api_token=...'"), so it is never returned verbatim.
_URL_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^\s'\"<>]+)")
_SECRET_PARAM_RE = re.compile(
    r"(?i)\b(api[_-]?token|api[_-]?key|access[_-]?key|token|key|secret|password|passwd|sig|signature)=([^&\s'\"]+)"
)
_SECRET_SETTINGS = (
    "news_api_key",
    "coingecko_api_key",
    "crawl4ai_api_token",
    "noaa_cdo_token",
    "akamai_inference_api_key",
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
    "database_url",
    "typesafe_api_key",
)
MAX_ERROR_CHARS = 300


def _redact_url(match: re.Match) -> str:
    scheme, rest = match.group(1), match.group(2)
    rest = re.sub(r"^[^/@]*@", "", rest)  # drop user:password@
    base = rest.split("?", 1)[0].split("#", 1)[0]
    return f"{scheme}{base}" + ("?<redacted>" if "?" in rest else "")


def sanitize_error(error: object) -> str:
    """Make upstream error text safe to return to API clients or logs:
    strip URL query strings and credentials, mask key=value secrets, and
    remove any configured secret values that still appear verbatim."""
    text = str(error)
    text = _URL_RE.sub(_redact_url, text)
    text = _SECRET_PARAM_RE.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    try:
        from ..config import get_settings

        settings = get_settings()
        for name in _SECRET_SETTINGS:
            value = getattr(settings, name, None)
            if value and len(value) >= 4:
                text = text.replace(value, "<redacted>")
    except ValueError:  # invalid settings (pydantic ValidationError) must not break error reporting
        return text[:MAX_ERROR_CHARS]
    if len(text) > MAX_ERROR_CHARS:
        text = text[:MAX_ERROR_CHARS] + "..."
    return text


def describe_exception(exc: BaseException) -> str:
    """One sanitized line for logging a provider failure (Jev/TypeSafe, Bedrock,
    embeddings): the exception type plus sanitize_error() of its text.

    Use this instead of ``exc_info=True`` / ``logger.exception`` wherever the
    exception can carry provider text: a traceback prints the raw message (and
    any chained cause), which can include API keys and tokened URLs."""
    text = sanitize_error(f"{type(exc).__name__}: {exc}")
    return " ".join(text.split())


def declared_user_agent() -> str:
    """The User-Agent for SEC EDGAR and the congressional disclosure sites.

    The SEC asks every automated client to declare who it is, with a contact
    email (https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data),
    and may block one that does not. The shipped default is a placeholder, so
    a deploy that never set SEC_EDGAR_USER_AGENT is refused here rather than
    sending it."""
    from ..config import get_settings

    value = get_settings().sec_edgar_user_agent.strip()
    if "@" not in value or "<" in value:
        raise SourceUnavailableError(
            "SEC_EDGAR_USER_AGENT must name the operator and a real contact email"
        )
    return value


class LiveRecords(list):
    """A live fetch's items plus an optional coverage note. An adapter returns
    this instead of a plain list when the source answered but only partly
    (e.g. some House PTR PDFs could not be read); resolve() puts the note in
    FetchResult.error while the status stays "live". Notes must be fixed,
    adapter-written text (they are still sanitized)."""

    def __init__(self, items=(), note: str | None = None):
        super().__init__(items)
        self.note = note


@dataclass
class FetchResult:
    """What a fetch actually did. `status` keeps substitution visible:
    live      real source answered (a non-null `error` on a live result is a
              partial-coverage note: the data is real but incomplete)
    sample    fixtures, because the caller asked for them (live=false)
    fallback  live failed and fixtures were substituted (data_mode "sample")
    unavailable  live failed and the caller refused fixtures (no items)"""

    items: list
    data_mode: str
    status: SourceStatus
    error: str | None = None


def resolve(live_fn, sample_fn, allow_live: bool, fallback: bool) -> FetchResult:
    if not allow_live:
        return FetchResult(sample_fn(), "sample", "sample")
    try:
        items = live_fn()
        note = getattr(items, "note", None)
        return FetchResult(list(items), "live", "live", sanitize_error(note) if note else None)
    except SourceUnavailableError as exc:
        error = sanitize_error(exc)
        if fallback:
            return FetchResult(sample_fn(), "sample", "fallback", error)
        return FetchResult([], "live", "unavailable", error)


@dataclass
class RawRecord:
    source_name: str
    source_type: str
    symbol: str
    payload: dict[str, Any]
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: datetime | None = None
    observed_at: datetime | None = None
    url: str | None = None


class SourceAdapter(ABC):
    name: ClassVar[str]
    source_type: ClassVar[str]
    fixture_file: ClassVar[str]

    @abstractmethod
    def fetch_live(self, symbol: str) -> list[RawRecord]:
        """Hit the real upstream source. Raise SourceUnavailableError on any
        network/auth/parse failure -- never raise anything else out of here."""

    def fetch_sample(self, symbol: str) -> list[RawRecord]:
        records = load_fixture(self.fixture_file)
        now = datetime.now(timezone.utc)
        return [
            RawRecord(
                source_name=self.name,
                source_type=self.source_type,
                symbol=symbol,
                payload=raw,
                retrieved_at=now,
                published_at=_parse_dt(raw.get("published_at")),
                observed_at=_parse_dt(raw.get("observed_at")) or _parse_dt(raw.get("published_at")),
                url=raw.get("url"),
            )
            for raw in records
            if raw.get("symbol", symbol).upper() == symbol.upper()
        ]

    def fetch_result(self, symbol: str, allow_live: bool = True, fallback: bool = True) -> "FetchResult":
        return resolve(
            lambda: self.fetch_live(symbol), lambda: self.fetch_sample(symbol), allow_live, fallback
        )

    def fetch(self, symbol: str, allow_live: bool = True) -> tuple[list[RawRecord], str]:
        """Returns (records, data_mode). Tries live first (if allowed), and
        falls back to labeled fixtures on failure so the demo survives an
        upstream outage. Callers that must not accept that substitution use
        fetch_result(fallback=False) and read the status instead."""
        result = self.fetch_result(symbol, allow_live)
        return result.items, result.data_mode


def load_fixture(filename: str) -> list[dict[str, Any]]:
    path = FIXTURES_DIR / filename
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
