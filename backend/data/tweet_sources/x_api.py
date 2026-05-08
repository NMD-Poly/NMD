"""X (Twitter) official API source — stub.

Strategy reference: STRATEGY.md §4.1 ("Twitter API ловит твит").

When `X_API_BEARER_TOKEN` is configured we'll switch to the official endpoint
for sub-second latency. Until then this source returns an empty list and stays
inert in the aggregator. The class still self-registers so the operator can
flip it on by setting `enabled = True` after providing the token.

Implementation roadmap (NOT in scope for Mode B):
  GET https://api.x.com/2/users/44196397/tweets?max_results=20
  Authorization: Bearer ${X_API_BEARER_TOKEN}

Polling cadence: at most once per 15 s on the free tier, every 1–2 s on a paid
plan. The aggregator already dedups by tweet id so increased frequency is safe.
"""

from __future__ import annotations

import logging
import os
from typing import ClassVar

from backend.data.tweet_sources import Tweet, register

logger = logging.getLogger(__name__)


class XAPISource:
    """Placeholder for the X official API integration."""

    name: ClassVar[str] = "x_api"
    enabled: bool = False  # opt-in: requires bearer token + implementation

    def __init__(self) -> None:
        token = os.getenv("X_API_BEARER_TOKEN", "").strip()
        # We do NOT auto-enable even when the token is set, because the live
        # implementation is not yet written. Setting `enabled = True` from
        # here would silently make the aggregator behave as if X API were
        # active. Operators can flip the switch by editing this file once the
        # client logic is wired.
        self._has_token = bool(token)

    def fetch(self) -> list[Tweet]:
        if not self.enabled:
            return []
        if not self._has_token:
            logger.warning("XAPISource enabled but X_API_BEARER_TOKEN is missing")
            return []
        # TODO: implement HTTP call once Mode B forward-test data shows we
        # need the latency improvement.
        logger.info("XAPISource.fetch() called but not implemented yet")
        return []


register(XAPISource())
