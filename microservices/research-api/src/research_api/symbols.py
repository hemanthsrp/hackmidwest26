"""The one rule for what a ticker looks like, so widening it later (funds, crypto,
non-US listings) is a change here and not in a dozen regular expressions.

shortcut: US-listed tickers only (1-5 capital letters). Revisit when another asset type
is added."""

import re

_SYMBOL = re.compile(r"[A-Z]{1,5}")


def is_symbol(value: object) -> bool:
    return isinstance(value, str) and _SYMBOL.fullmatch(value) is not None
