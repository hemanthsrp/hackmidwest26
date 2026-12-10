"""SEC and the congressional disclosure sites ask automated clients to declare a
real contact. The placeholder default must never go out on the wire."""

import httpx
import pytest

from scraper_analysis import config
from scraper_analysis.sources.base import SourceUnavailableError, declared_user_agent
from scraper_analysis.sources.congressional import SenateEfdAdapter
from scraper_analysis.sources.house_clerk import HouseClerkAdapter
from scraper_analysis.sources.sec_edgar import SecEdgarAdapter


class _Settings:
    def __init__(self, user_agent: str):
        self.sec_edgar_user_agent = user_agent


def _use(monkeypatch, user_agent: str):
    monkeypatch.setattr(config, "get_settings", lambda: _Settings(user_agent))


@pytest.mark.parametrize(
    "user_agent",
    [
        "hackmidwest-scraper-analysis <set-contact-email>",
        "Folio <contact-email>",
        "Folio",
        "",
    ],
)
def test_placeholder_or_missing_contact_is_refused(monkeypatch, user_agent):
    _use(monkeypatch, user_agent)
    with pytest.raises(SourceUnavailableError, match="real contact email"):
        declared_user_agent()


def test_a_real_contact_is_used_as_given(monkeypatch):
    _use(monkeypatch, "  Folio ops@example.com ")
    assert declared_user_agent() == "Folio ops@example.com"


@pytest.mark.parametrize("adapter", [SecEdgarAdapter, SenateEfdAdapter, HouseClerkAdapter])
def test_adapters_refuse_before_any_request(monkeypatch, adapter):
    _use(monkeypatch, "hackmidwest-scraper-analysis <set-contact-email>")

    def no_network(*args, **kwargs):
        raise AssertionError("a request was attempted with the placeholder User-Agent")

    monkeypatch.setattr(httpx, "Client", no_network)
    monkeypatch.setattr(httpx, "get", no_network)
    with pytest.raises(SourceUnavailableError):
        adapter().fetch_live("AAPL")
