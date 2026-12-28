"""The one rule for what a ticker looks like, so widening it later (funds, crypto,
non-US listings) is a change here and not in a dozen regular expressions.

shortcut: US-listed tickers only (1-5 capital letters). Revisit when another asset type
is added."""

import re

_SYMBOL = re.compile(r"[A-Z]{1,5}")


def is_symbol(value: object) -> bool:
    return isinstance(value, str) and _SYMBOL.fullmatch(value) is not None


# A ticker on any exchange, Yahoo style (7203.T, MC.PA, BRK-B): quotes and charts only. The research
# pipeline, the portfolio and the broker still take US tickers through is_symbol.
_QUOTE_SYMBOL = re.compile(r"[A-Z0-9]{1,12}(?:[.-][A-Z0-9]{1,4})?")


def is_quote_symbol(value: object) -> bool:
    return isinstance(value, str) and _QUOTE_SYMBOL.fullmatch(value) is not None
