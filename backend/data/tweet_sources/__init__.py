"""Pluggable Musk-tweet source registry (STRATEGY.md §4.1, §6).

Adding a new source is a drop-in: implement the `TweetSource` Protocol in a new
module under this package, register it at import time, and (optionally) add the
source name to `TWEET_SOURCES` in `.env`.

Aggregation order:
1. The router asks `fetch_all_enabled()` for every enabled source.
2. Each source returns a list of `Tweet` (may be empty on failure — sources
   never raise back to the registry, they log and degrade).
3. The aggregator dedups by `Tweet.id` and writes the union to DuckDB.

The registry is a process-local dict; in tests we reset it between cases.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, replace as dc_replace
from datetime import datetime
from typing import Iterable, Protocol

logger = logging.getLogger(__name__)


@dataclass
class Tweet:
    id: str
    text: str
    timestamp: datetime
    url: str
    source: str
    fetched_at: datetime
    stale: bool = False


class TweetSource(Protocol):
    """Contract for any new tweet ingestion pipeline.

    Implementations should:
      * Carry a unique `name` (used by the env-var allowlist).
      * Default `enabled` to `True`; the registry consults the env to filter.
      * Never raise from `fetch()` — return `[]` and log warnings.
    """

    name: str
    enabled: bool

    def fetch(self) -> list[Tweet]: ...


_REGISTRY: dict[str, TweetSource] = {}


def register(source: TweetSource) -> None:
    """Register a source. Re-registering the same name silently replaces."""
    _REGISTRY[source.name] = source
    logger.info("Registered tweet source: %s", source.name)


def unregister(name: str) -> None:
    """Test helper: remove a registered source."""
    _REGISTRY.pop(name, None)


def all_sources() -> dict[str, TweetSource]:
    """Return a snapshot of the registry. Mutating the result has no effect."""
    return dict(_REGISTRY)


def enabled_source_names() -> list[str]:
    """Source names selected by the operator via TWEET_SOURCES env var.

    If TWEET_SOURCES is unset or empty, all registered sources are enabled.
    Comma-separated names are case-insensitive.
    """
    raw = os.getenv("TWEET_SOURCES", "").strip()
    if not raw:
        return list(_REGISTRY.keys())
    requested = [n.strip().lower() for n in raw.split(",") if n.strip()]
    return [n for n in _REGISTRY.keys() if n.lower() in requested]


def fetch_all_enabled() -> list[Tweet]:
    """Run all enabled sources, dedup by Tweet.id, sort newest first.

    Sources that raise (despite the contract) are skipped with a warning.
    """
    selected = enabled_source_names()
    aggregated: dict[str, Tweet] = {}

    for name in selected:
        source = _REGISTRY.get(name)
        if source is None or not source.enabled:
            continue
        try:
            for t in source.fetch():
                # Keep the freshest fetched_at when we see duplicates.
                existing = aggregated.get(t.id)
                if existing is None or t.fetched_at > existing.fetched_at:
                    aggregated[t.id] = t
        except Exception as exc:
            logger.warning("Tweet source %s raised in fetch(): %s", name, exc)

    return sorted(aggregated.values(), key=lambda t: t.timestamp, reverse=True)


# --- Built-in source registration --------------------------------------------
# Importing the modules below triggers their registration side effect. We do
# this here (not at the call site) so any consumer of `fetch_all_enabled()` or
# `all_sources()` automatically picks up the built-ins without further setup.

from backend.data.tweet_sources import nitter as _nitter_module      # noqa: F401, E402
from backend.data.tweet_sources import xtracker as _xtracker_module  # noqa: F401, E402
from backend.data.tweet_sources import x_api as _x_api_module        # noqa: F401, E402
from backend.data.tweet_sources import webhook as _webhook_module     # noqa: F401, E402


__all__ = [
    "Tweet",
    "TweetSource",
    "register",
    "unregister",
    "all_sources",
    "enabled_source_names",
    "fetch_all_enabled",
]
