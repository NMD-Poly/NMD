from backend.scripts.fetch_resolved_2025 import (
    _extract_resolved_window,
    _format_window,
    _parse_bracket,
)


def test_parse_bracket_supports_gamma_question_formats() -> None:
    assert _parse_bracket("Will Elon tweet less than 200 times September 5-12?") == (
        0,
        199,
    )
    assert _parse_bracket("Will Elon tweet 600 or more times September 5-12?") == (
        600,
        None,
    )
    assert _parse_bracket("Will Elon tweet between 220 and 239 times September 5-12?") == (
        220,
        239,
    )
    assert _parse_bracket("Will Elon tweet 100–124 times April 11–18?") == (
        100,
        124,
    )


def test_extract_resolved_window_uses_outcome_price_fallback() -> None:
    event = {
        "title": "Elon Musk # of tweets September 5-12?",
        "startDate": "2025-09-05T16:18:02.01506Z",
        "endDate": "2025-09-12T16:00:00Z",
        "markets": [
            {
                "question": "Will Elon tweet between 220 and 239 times September 5–12?",
                "winner": None,
                "outcomePrices": '["1", "0"]',
            },
        ],
    }

    window = _extract_resolved_window(event)

    assert window is not None
    assert window.midpoint == 229
    assert window.window_hours == 168.0
    assert _format_window(window) == "(229, 168.0),  # 2025-09-05 – 2025-09-11"


def test_extract_resolved_window_skips_daily_count_markets() -> None:
    event = {
        "title": "Elon Musk tweets 25+ times Thursday?",
        "startDate": "2025-08-05T16:00:00Z",
        "endDate": "2025-08-08T16:00:00Z",
        "markets": [
            {
                "question": "Elon Musk tweets 25+ times Thursday?",
                "outcomePrices": '["1", "0"]',
            },
        ],
    }

    assert _extract_resolved_window(event) is None


def test_extract_resolved_window_skips_noncanonical_partial_windows() -> None:
    event = {
        "title": "Elon Musk # of tweets April 4-11? (Lower Brackets)",
        "startDate": "2025-04-07T00:00:00Z",
        "endDate": "2025-04-11T00:00:00Z",
        "markets": [
            {
                "question": "Will Elon tweet 180-189 times April 4 - 11?",
                "outcomePrices": '["1", "0"]',
            },
        ],
    }

    assert _extract_resolved_window(event) is None
