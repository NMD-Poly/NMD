"""Tests for historical resolved market helpers."""
from __future__ import annotations

import duckdb
import pytest
from datetime import date

from backend.data.historical_rates import (
    CALIBRATION_WINDOWS,
    HISTORICAL_WINDOWS,
    HISTORICAL_OBSERVATIONS_WITH_DATES,
    HISTORICAL_WINDOWS_WITH_DATES,
    RESOLVED_MARKETS,
    SEM_INTERVAL,
    _bracket_midpoint,
    _parse_actual_bracket,
    _parse_period_hours,
    add_resolved_market,
    excluded_historical_windows,
    find_overlapping_windows,
    included_historical_windows,
    load_model,
    load_paper_trade_windows,
    load_paper_trade_windows_with_dates,
)
from backend.engine.rate_model import GammaPoissonModel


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


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("90-114", (90, 114)),
        ("90–114", (90, 114)),
        ("115+", (115, None)),
        ("less than 50", (0, 49)),
        ("<50", (0, 49)),
    ],
)
def test_parse_actual_bracket(label: str, expected: tuple[int, int | None]) -> None:
    assert _parse_actual_bracket(label) == expected


def test_bracket_midpoint_handles_bounded_and_open_brackets() -> None:
    assert _bracket_midpoint(90, 114) == 102
    assert _bracket_midpoint(115, None) == 143
    assert _bracket_midpoint(0, 49) == 24


def test_parse_period_hours_from_label() -> None:
    assert _parse_period_hours("May 5–12 2026 (168h)") == 168.0
    assert _parse_period_hours("May 5–7 2026 (48.5h)") == 48.5
    assert _parse_period_hours("May 5–12 2026") == 168.0
    assert _parse_period_hours(None) == 168.0


def test_included_historical_windows_are_independent() -> None:
    included = included_historical_windows()

    assert len(HISTORICAL_WINDOWS) == 58
    assert len(HISTORICAL_WINDOWS_WITH_DATES) == 58
    assert len(included) == len(HISTORICAL_WINDOWS)
    assert find_overlapping_windows(included) == []
    assert len({(window.start, window.end) for window in included}) == len(included)


def test_excluded_historical_windows_keep_audit_reason() -> None:
    excluded = excluded_historical_windows()

    assert excluded
    assert all(window.exclusion_reason for window in excluded)


def test_interval_censored_windows_use_midpoint_representative() -> None:
    window = next(
        item
        for item in CALIBRATION_WINDOWS
        if item.count_semantics == SEM_INTERVAL
        and item.start.isoformat() == "2026-01-19"
    )

    assert (window.count_min, window.count_max) == (90, 114)
    assert window.representative_count == 102
    assert window.as_fit_tuple() == (102, 48.0)


def test_interval_censored_windows_expose_discrete_uniform_count_moments() -> None:
    window = next(
        item
        for item in CALIBRATION_WINDOWS
        if item.count_semantics == SEM_INTERVAL
        and item.start.isoformat() == "2026-01-19"
    )

    observation = window.as_rate_observation()

    assert observation.mean_count == pytest.approx(102.0)
    assert observation.count_variance == pytest.approx(((114 - 90 + 1) ** 2 - 1) / 12)
    assert observation.hours == 48.0


def test_clean_historical_prior_parameters() -> None:
    model = GammaPoissonModel.fit(HISTORICAL_WINDOWS)

    assert model.alpha == pytest.approx(5.2082)
    assert model.beta == pytest.approx(3.8610)
    assert model.prior_mean_rate == pytest.approx(1.3489, rel=1e-4)


def test_load_paper_trade_windows_reads_distinct_resolved_winners() -> None:
    conn = duckdb.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                actual_bracket VARCHAR,
                period_label VARCHAR,
                resolved_yes BOOLEAN
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades VALUES
                ('90-114', 'May 5–12 2026 (168h)', TRUE),
                ('90-114', 'May 5–12 2026 (168h)', TRUE),
                ('115+', 'May 12–14 2026 (48h)', TRUE),
                ('less than 50', 'May 14–21 2026', TRUE),
                ('40-65', 'May 21–28 2026 (168h)', FALSE),
                (NULL, 'May 28–June 4 2026 (168h)', TRUE)
            """
        )

        assert sorted(load_paper_trade_windows(conn)) == sorted(
            [
                (102, 168.0),
                (143, 48.0),
                (24, 168.0),
            ]
        )
    finally:
        conn.close()


def test_load_paper_trade_windows_returns_empty_without_table() -> None:
    conn = duckdb.connect(":memory:")
    try:
        assert load_paper_trade_windows(conn) == []
    finally:
        conn.close()


def test_load_paper_trade_windows_with_dates_parses_close_date() -> None:
    conn = duckdb.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE TABLE paper_trades (
                actual_bracket VARCHAR,
                period_label VARCHAR,
                market_close_date VARCHAR,
                resolved_yes BOOLEAN
            )
            """
        )
        conn.execute(
            """
            INSERT INTO paper_trades VALUES
                ('90-114', 'May 5–12 2026 (168h)', '2026-05-12T16:00:00Z', TRUE),
                ('115+', 'May 12–14 2026 (48h)', '2026-05-14', TRUE),
                ('bad', 'May 12–14 2026 (48h)', '2026-05-14', TRUE),
                ('40-65', 'May 21–28 2026 (168h)', NULL, TRUE)
            """
        )

        assert sorted(load_paper_trade_windows_with_dates(conn)) == sorted(
            [
                (102, 168.0, date(2026, 5, 12)),
                (143, 48.0, date(2026, 5, 14)),
            ]
        )
    finally:
        conn.close()


def test_load_model_uses_recency_weighted_fit() -> None:
    reference_date = date(2026, 5, 30)
    tau_days = 45.0

    expected = GammaPoissonModel.fit_recency_weighted_observations(
        HISTORICAL_OBSERVATIONS_WITH_DATES,
        reference_date=reference_date,
        tau_days=tau_days,
    )
    model = load_model(reference_date=reference_date, tau_days=tau_days)

    assert model.alpha == expected.alpha
    assert model.beta == expected.beta
