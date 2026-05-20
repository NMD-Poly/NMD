"""Tests for Polymarket Gamma market parsing."""

from backend.data.polymarket import _parse_market


def test_parse_market_reads_resolution_fields() -> None:
    market = _parse_market(
        {
            "conditionId": "0x123",
            "question": "Will Elon Musk post 40-65 times?",
            "outcomePrices": '["0.12", "0.88"]',
            "volume": "1000",
            "volume24hr": "25",
            "endDate": "2026-05-09T16:00:00Z",
            "resolved": "true",
            "winner": "yes",
        }
    )

    assert market is not None
    assert market.resolved is True
    assert market.winner == "YES"
