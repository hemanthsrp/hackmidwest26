import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from scraper_analysis.sources import sec_edgar
from scraper_analysis.sources.sec_edgar import SecEdgarAdapter


def test_fetch_sample_returns_fixture_records_for_known_symbol():
    adapter = SecEdgarAdapter()
    records = adapter.fetch_sample("AAPL")

    assert len(records) == 2
    forms = {r.payload["form_type"] for r in records}
    assert forms == {"4", "8-K"}
    assert all(r.symbol == "AAPL" for r in records)
    assert all(r.source_type == "sec_filing" for r in records)


def test_fetch_sample_filters_by_symbol():
    adapter = SecEdgarAdapter()
    records = adapter.fetch_sample("TSLA")
    assert records == []


def test_fetch_falls_back_to_sample_when_live_disallowed():
    adapter = SecEdgarAdapter()
    records, data_mode = adapter.fetch("AAPL", allow_live=False)
    assert data_mode == "sample"
    assert len(records) == 2


def test_requests_from_several_threads_share_one_pace(monkeypatch):
    monkeypatch.setattr(sec_edgar, "_MIN_GAP_SECONDS", 0.05)
    request = httpx.Request("GET", "https://data.sec.gov/submissions/x.json")
    started = time.monotonic()

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: sec_edgar._pace(request), range(6)))

    # Six requests need five gaps, however many threads send them.
    assert time.monotonic() - started >= 5 * 0.05 - 0.01
