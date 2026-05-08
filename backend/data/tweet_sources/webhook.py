"""Webhook tweet source — stub.

Strategy reference: STRATEGY.md §4.1.

This source does not poll. Inbound tweets are pushed by an external service
(e.g. an IFTTT-style relay or a Cloudflare Worker watching X) into an HTTP
endpoint that we will add to `backend/routes/`. Pushed tweets land in DuckDB
directly; the source's `fetch()` simply returns the most recent rows so the
aggregator surfaces them next to the polled sources.

Currently disabled. Returns `[]` to keep the aggregator quiet until the
inbound endpoint is implemented.
"""

from __future__ import annotations

from typing import ClassVar

from backend.data.tweet_sources import Tweet, register


class WebhookSource:
    name: ClassVar[str] = "webhook"
    enabled: bool = False

    def fetch(self) -> list[Tweet]:
        return []


register(WebhookSource())
