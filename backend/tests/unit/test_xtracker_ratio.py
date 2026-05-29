"""Unit coverage for xtracker_ratio.py pure helpers."""

from __future__ import annotations

from datetime import datetime, timezone

from backend.scripts.xtracker_ratio import (
    RatioRow,
    _candidate_from_market,
    _format_period,
    _legacy_parse_bracket,
    format_report,
)


def test_candidate_from_current_question_format() -> None:
    candidate = _candidate_from_market(
        {
            "question": "Will Elon Musk post 240-259 tweets from Apr 28 to May 4?",
            "outcomePrices": '["0.999", "0.001"]',
            "endDate": "2026-05-04T16:00:00Z",
        }
    )

    assert candidate is not None
    assert candidate.bracket_won == "240-259"
    assert candidate.midpoint == 249.5
    assert candidate.period_start.isoformat() == "2026-04-28T00:00:00+00:00"


def test_candidate_from_legacy_question_format_and_event_title() -> None:
    candidate = _candidate_from_market(
        {
            "question": "Will Elon tweet less than 100 times?",
            "outcomePrices": [1.0, 0.0],
            "endDate": "2026-04-18T00:00:00Z",
            "events": [
                {
                    "title": "Elon Musk # of tweets April 11-18?",
                    "slug": "elon-musk-of-tweets-april-11-18",
                }
            ],
        }
    )

    assert candidate is not None
    assert candidate.bracket_won == "<100"
    assert candidate.midpoint == 49.5
    assert candidate.period_start.isoformat() == "2026-04-11T00:00:00+00:00"


def test_legacy_parse_bracket() -> None:
    assert _legacy_parse_bracket("Will Elon tweet between 40 and 49 times?") == (40, 49)
    assert _legacy_parse_bracket("Will Elon tweet 90–104 times July 4–11?") == (90, 104)
    assert _legacy_parse_bracket("Will Elon tweet less than 100 times May 2–9?") == (0, 99)
    assert _legacy_parse_bracket("Will Elon tweet 300+ times?") == (300, None)


def test_format_period_and_report() -> None:
    start = datetime(2026, 4, 28, tzinfo=timezone.utc)
    end = datetime(2026, 5, 4, tzinfo=timezone.utc)
    assert _format_period(start, end) == "Apr 28-May 4"

    report = format_report(
        [
            RatioRow("Apr 28-May 4", "240-259", 249.5, 271, 271 / 249.5),
            RatioRow("May 5-May 12", "200-219", 209.5, None, None, "XTRACKER_TIMEOUT"),
            RatioRow("May 12-May 19", "180-199", 189.5, 200, 200 / 189.5),
        ]
    )

    assert "| Apr 28-May 4 | 240-259 | 249.5 | 271 | 1.086 |" in report
    assert "XTRACKER_TIMEOUT" in report
    assert "Median ratio:" in report
    assert "Suggested XTRACKER_CORRECTION = 1/median =" in report
    assert "N samples: 2" in report


def test_format_report_handles_zero_median_without_crashing() -> None:
    report = format_report(
        [
            RatioRow("Apr 1-Apr 8", "40-65", 52.5, 0, 0.0),
        ]
    )

    assert "Median ratio:  0.000" in report
    assert "Suggested XTRACKER_CORRECTION = 1/median = n/a" in report
