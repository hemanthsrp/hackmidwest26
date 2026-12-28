"""Test-wide setup.

The SEC and congressional adapters refuse to run without a real contact in
SEC_EDGAR_USER_AGENT. A developer's .env supplies one, CI has none, so the
suite sets a fake one itself. It has to be in place before get_settings()
first builds (and caches) the settings, which is why it lives at import time.
"""

import os

os.environ["SEC_EDGAR_USER_AGENT"] = "folio-tests tests@example.invalid"
# A developer's own CoinGecko key must never reach a test, and a test that wants one sets it itself.
os.environ["COINGECKO_API_KEY"] = ""
os.environ["CRYPTO_REQUIRES_KEY"] = "false"
# A developer's own web search setup must never reach a test either.
os.environ["SEARXNG_URL"] = ""
os.environ["CRAWL4AI_URL"] = ""
