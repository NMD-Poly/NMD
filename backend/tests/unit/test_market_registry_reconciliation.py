"""Tests for resolved-market registry reconciliation against CLOB history."""

from backend.scripts.reconcile_market_registry import reconcile_registry_rows


def test_reconcile_registry_rows_corrects_stale_gamma_outcome_prices() -> None:
    registry = [
        {
            "event_id": "event-1",
            "question": "Will Elon tweet 180-194 times?",
            "token_id": "token-a",
            "winner_yes": False,
            "outcome_prices": [0.0, 1.0],
        },
        {
            "event_id": "event-1",
            "question": "Will Elon tweet 195-209 times?",
            "token_id": "token-b",
            "winner_yes": True,
            "outcome_prices": [1.0, 0.0],
        },
    ]
    prices = {
        "token-a": {"points": [{"t": 1, "p": 0.99}]},
        "token-b": {"points": [{"t": 1, "p": 0.01}]},
    }

    result = reconcile_registry_rows(registry, prices)

    assert result.changed == 2
    assert result.rows[0]["winner_yes"] is True
    assert result.rows[0]["winner_source"] == "clob_final_price"
    assert result.rows[0]["winner_reconciled_from"] is False
    assert result.rows[1]["winner_yes"] is False
    assert result.rows[1]["winner_source"] == "clob_final_price"
    assert result.rows[1]["winner_reconciled_from"] is True
