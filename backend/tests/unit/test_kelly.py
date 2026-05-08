"""Unit tests for backend/engine/kelly.py

Run with: pytest backend/tests/unit/test_kelly.py -v
No external API calls or environment variables needed.
"""

import pytest
from backend.engine.kelly import compute_kelly


# --- Happy path (from TDD.md FR-004) ---

def test_happy_path_values():
    # p_model=0.70, p_market=0.55, bankroll=1000
    # full_kelly = (0.70 - 0.55) / (1 - 0.55) = 0.15 / 0.45 = 0.3333
    # kelly_fraction = 0.3333 * 0.25 = 0.0833
    # recommended_size = 1000 * 0.0833 = 83.33
    result = compute_kelly(p_model=0.70, p_market=0.55, bankroll=1000)
    assert abs(result.full_kelly - 0.3333) < 0.001
    assert abs(result.kelly_fraction - 0.0833) < 0.001
    assert abs(result.recommended_size - 83.33) < 0.5


def test_zero_edge_returns_zero():
    result = compute_kelly(p_model=0.55, p_market=0.55, bankroll=1000)
    assert result.kelly_fraction == 0.0
    assert result.recommended_size == 0.0
    assert result.full_kelly == 0.0


def test_negative_edge_returns_zero():
    result = compute_kelly(p_model=0.40, p_market=0.60, bankroll=1000)
    assert result.recommended_size == 0.0


def test_output_never_negative_extreme_inputs():
    result = compute_kelly(p_model=0.10, p_market=0.90, bankroll=1000)
    assert result.recommended_size >= 0.0
    assert result.kelly_fraction >= 0.0


# --- Safety factor (fractional Kelly cap) ---

def test_default_safety_factor_is_025():
    result = compute_kelly(p_model=0.80, p_market=0.50, bankroll=1000)
    # full_kelly = 0.30 / 0.50 = 0.60
    # with 0.25 factor → 0.15
    assert abs(result.kelly_fraction - result.full_kelly * 0.25) < 1e-6


def test_custom_safety_factor():
    result_full = compute_kelly(p_model=0.70, p_market=0.55, bankroll=1000, safety_factor=1.0)
    result_half = compute_kelly(p_model=0.70, p_market=0.55, bankroll=1000, safety_factor=0.5)
    assert abs(result_full.kelly_fraction - result_half.kelly_fraction * 2) < 1e-4


# --- Bankroll scaling ---

def test_recommended_size_scales_with_bankroll():
    result_1k = compute_kelly(p_model=0.70, p_market=0.55, bankroll=1000)
    result_2k = compute_kelly(p_model=0.70, p_market=0.55, bankroll=2000)
    assert abs(result_2k.recommended_size - result_1k.recommended_size * 2) < 0.01


def test_zero_bankroll_returns_zero_size():
    result = compute_kelly(p_model=0.70, p_market=0.55, bankroll=0)
    assert result.recommended_size == 0.0


# --- Kelly formula correctness ---

def test_kelly_formula():
    # Kelly formula: f* = edge / (1 - p_market)
    p_model, p_market = 0.65, 0.45
    result = compute_kelly(p_model=p_model, p_market=p_market, bankroll=500, safety_factor=1.0)
    expected_full_kelly = (p_model - p_market) / (1 - p_market)
    assert abs(result.full_kelly - expected_full_kelly) < 1e-4


# --- Invalid inputs raise ValueError ---

def test_invalid_p_model_above_one():
    with pytest.raises(ValueError, match="p_model"):
        compute_kelly(p_model=1.5, p_market=0.5, bankroll=1000)


def test_invalid_p_model_below_zero():
    with pytest.raises(ValueError, match="p_model"):
        compute_kelly(p_model=-0.1, p_market=0.5, bankroll=1000)


def test_invalid_p_market_at_zero():
    # p_market must be in (0, 1) open — exactly 0 would cause division by zero
    with pytest.raises(ValueError, match="p_market"):
        compute_kelly(p_model=0.5, p_market=0.0, bankroll=1000)


def test_invalid_p_market_at_one():
    with pytest.raises(ValueError, match="p_market"):
        compute_kelly(p_model=0.5, p_market=1.0, bankroll=1000)


def test_negative_bankroll_raises():
    with pytest.raises(ValueError, match="bankroll"):
        compute_kelly(p_model=0.7, p_market=0.5, bankroll=-100)
