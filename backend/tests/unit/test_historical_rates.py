"""Tests for historical resolved market helpers."""
from __future__ import annotations

import pytest

from backend.data.historical_rates import RESOLVED_MARKETS, add_resolved_market


def test_add_resolved_market_appends_entry() -> None:
    before = len(RESOLVED_MARKETS)

    entry = add_resolved_market(7, 10, 20, 15, True)

    try:
        assert len(RESOLVED_MARKETS) == before + 1
        assert entry == {
            "period_days": 7,
            "bracket_min": 10,
            "bracket_max": 20,
            "actual_count": 15,
            "resolved_yes": True,
            "anomaly_flag": False,
            "notes": "",
        }
        assert RESOLVED_MARKETS[-1] is entry
    finally:
        RESOLVED_MARKETS.pop()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"period_days": 0}, "period_days must be an int > 0"),
        ({"bracket_min": 0}, "bracket_min must be an int > 0"),
        ({"bracket_max": 0}, "bracket_max must be an int > 0"),
        ({"actual_count": -1}, "actual_count must be an int >= 0"),
        ({"resolved_yes": 1}, "resolved_yes must be a bool"),
        ({"anomaly_flag": 1}, "anomaly_flag must be a bool"),
        ({"notes": None}, "notes must be a str"),
    ],
)
def test_add_resolved_market_validates_inputs(
    kwargs: dict[str, object],
    message: str,
) -> None:
    params: dict[str, object] = {
        "period_days": 7,
        "bracket_min": 10,
        "bracket_max": 20,
        "actual_count": 15,
        "resolved_yes": True,
    }
    params.update(kwargs)

    with pytest.raises(ValueError, match=message):
        add_resolved_market(**params)
