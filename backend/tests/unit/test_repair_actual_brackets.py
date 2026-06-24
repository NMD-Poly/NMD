from __future__ import annotations

import asyncio

import duckdb

from backend.data.polymarket import PolymarketMarket
from backend.scripts import repair_actual_brackets as repair


def _make_conn() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE paper_trades (
            id VARCHAR PRIMARY KEY,
            market_id VARCHAR NOT NULL,
            event_slug VARCHAR DEFAULT NULL,
            bracket VARCHAR NOT NULL,
            period_label VARCHAR DEFAULT '',
            status VARCHAR NOT NULL,
            actual_bracket VARCHAR DEFAULT NULL
        )
        """
    )
    return conn


def test_repair_actual_brackets_dry_run_does_not_mutate(
    monkeypatch,
) -> None:
    conn = _make_conn()
    try:
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, market_id, event_slug, bracket, period_label, status, actual_bracket)
            VALUES
              ('needs-repair', 'market-1', 'event-1', '160-179',
               'May 22 - May 29, 2026', 'resolved', NULL),
              ('already-known', 'market-2', 'event-1', '180-199',
               'May 22 - May 29, 2026', 'resolved', '180-199')
            """
        )

        async def fake_fetch_event_actual_bracket(slug: str) -> str | None:
            assert slug == "event-1"
            return "180-199"

        monkeypatch.setattr(
            repair,
            "fetch_event_actual_bracket",
            fake_fetch_event_actual_bracket,
        )

        result = asyncio.run(repair.repair_actual_brackets(conn, apply=False))

        assert result.candidates == 1
        assert result.proposed == 1
        assert result.applied == 0
        actual = conn.execute(
            "SELECT actual_bracket FROM paper_trades WHERE id = 'needs-repair'"
        ).fetchone()
        assert actual == (None,)
    finally:
        conn.close()


def test_repair_actual_brackets_apply_updates_missing_actual_only(
    monkeypatch,
) -> None:
    conn = _make_conn()
    try:
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, market_id, event_slug, bracket, period_label, status, actual_bracket)
            VALUES
              ('needs-repair', 'market-1', 'event-1', '160-179',
               'May 22 - May 29, 2026', 'resolved', NULL),
              ('open-trade', 'market-2', 'event-1', '180-199',
               'May 22 - May 29, 2026', 'open', NULL)
            """
        )

        async def fake_fetch_event_actual_bracket(slug: str) -> str | None:
            assert slug == "event-1"
            return "180-199"

        monkeypatch.setattr(
            repair,
            "fetch_event_actual_bracket",
            fake_fetch_event_actual_bracket,
        )

        result = asyncio.run(repair.repair_actual_brackets(conn, apply=True))

        assert result.candidates == 1
        assert result.proposed == 1
        assert result.applied == 1
        rows = conn.execute(
            """
            SELECT id, actual_bracket
            FROM paper_trades
            ORDER BY id
            """
        ).fetchall()
        assert rows == [("needs-repair", "180-199"), ("open-trade", None)]

        second = asyncio.run(repair.repair_actual_brackets(conn, apply=False))
        assert second.candidates == 0
    finally:
        conn.close()


def test_repair_actual_brackets_recovers_event_slug_from_market_lookup(
    monkeypatch,
) -> None:
    conn = _make_conn()
    try:
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, market_id, event_slug, bracket, period_label, status, actual_bracket)
            VALUES
              ('old-row', 'legacy-market', NULL, '220-239',
               'May 22 - May 29, 2026', 'resolved', NULL)
            """
        )

        async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
            assert market_id == "legacy-market"
            return PolymarketMarket(
                id=market_id,
                question="Will Elon Musk tweet 220-239 times?",
                yes_price=0.01,
                no_price=0.99,
                volume=1000.0,
                volume_24h=50.0,
                close_date="2026-05-29T16:00:00Z",
                slug="event-legacy",
                resolved=True,
                winner="NO",
            )

        async def fake_fetch_event_actual_bracket(slug: str) -> str | None:
            assert slug == "event-legacy"
            return "180-199"

        monkeypatch.setattr(repair, "fetch_market_by_id", fake_fetch_market_by_id)
        monkeypatch.setattr(
            repair,
            "fetch_event_actual_bracket",
            fake_fetch_event_actual_bracket,
        )

        result = asyncio.run(repair.repair_actual_brackets(conn, apply=True))

        assert result.applied == 1
        assert result.proposals[0].slug_source == "market_lookup"
        row = conn.execute(
            "SELECT event_slug, actual_bracket FROM paper_trades WHERE id = 'old-row'"
        ).fetchone()
        assert row == ("event-legacy", "180-199")
    finally:
        conn.close()


def test_repair_actual_brackets_skips_market_lookup_failures(
    monkeypatch,
) -> None:
    conn = _make_conn()
    try:
        conn.execute(
            """
            INSERT INTO paper_trades
              (id, market_id, event_slug, bracket, period_label, status, actual_bracket)
            VALUES
              ('old-row', 'legacy-market', NULL, '220-239',
               'May 22 - May 29, 2026', 'resolved', NULL)
            """
        )

        async def fake_fetch_market_by_id(market_id: str) -> PolymarketMarket | None:
            raise RuntimeError(f"lookup failed for {market_id}")

        monkeypatch.setattr(repair, "fetch_market_by_id", fake_fetch_market_by_id)

        result = asyncio.run(repair.repair_actual_brackets(conn, apply=True))

        assert result.applied == 0
        assert result.skipped == 1
        assert result.skips[0].reason == "market_lookup_failed:RuntimeError"
        row = conn.execute(
            "SELECT event_slug, actual_bracket FROM paper_trades WHERE id = 'old-row'"
        ).fetchone()
        assert row == (None, None)
    finally:
        conn.close()
