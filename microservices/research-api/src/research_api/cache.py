"""A size bound for the process-local caches. Their keys come from callers (any
A-Z symbol of 1-5 letters, any free-text query), and an entry that is never asked for
again is never replaced, so without a bound they only grow."""

CACHE_LIMIT = 500


def prune(cache: dict, limit: int = CACHE_LIMIT) -> None:
    """Keep a {key: (expires_at, value)} cache to ``limit`` entries: the expired ones go
    first, then whichever would expire soonest. Safe to call while other threads add."""
    if len(cache) <= limit:
        return
    from time import monotonic

    now = monotonic()
    live = []
    for key, entry in list(cache.items()):
        if entry[0] <= now:
            cache.pop(key, None)
        else:
            live.append((entry[0], key))
    for _, key in sorted(live, key=lambda item: item[0])[: max(0, len(live) - limit)]:
        cache.pop(key, None)
