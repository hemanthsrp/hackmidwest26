"""Test-wide setup.

The SEC and congressional adapters refuse to run without a real contact in
SEC_EDGAR_USER_AGENT. A developer's .env supplies one, CI has none, so the
suite sets a fake one itself. It has to be in place before get_settings()
first builds (and caches) the settings, which is why it lives at import time.
"""

import os

os.environ["SEC_EDGAR_USER_AGENT"] = "folio-tests tests@example.invalid"
