"""Unit tests for backend/engine/edge.py

Run with: pytest backend/tests/unit/test_edge.py -v
No external API calls or environment variables needed.
"""

import pytest
from backend.engine.edge import compute_edge, Direction


# --- Happy paths (from TDD.md FR-003) ---

def test_positive_edge_direction_yes():
    result = compute_edge(p_model=0.70, p_market=0.55)
    assert abs(result.edge - 0.15) < 1e-9
    assert result.direction == Direction.YES


def test_negative_edge_direction_no():
    result = compute_edge(p_model=0.40, p_market=0.60)
    assert abs(result.edge - (-0.20)) < 1e-9
    assert result.direction == Direction.NO


def test_small_edge_direction_none():
    # |edge| = 0.02 < threshold 0.05 → NONE
    result = compute_edge(p_model=0.60, p_market=0.58)
    assert result.direction == Direction.NONE


def test_exact_threshold_is_inclusive():
    # |edge| = 0.05 exactly equals threshold → YES (not NONE)
    result = compute_edge(p_model=0.55, p_market=0.50)
    assert abs(result.edge - 0.05) < 1e-9
    assert result.direction == Direction.YES


# --- Edge value accuracy ---

def test_edge_value_correct():
    result = compute_edge(p_model=0.80, p_market=0.60)
    assert abs(result.edge - 0.20) < 1e-9


def test_edge_stores_inputs():
    result = compute_edge(p_model=0.70, p_market=0.55)
    assert result.p_model == 0.70
    assert result.p_market == 0.55


# --- Custom threshold ---

def test_custom_threshold_lower():
    # With threshold=0.03, edge=0.04 should give YES
    result = compute_edge(p_model=0.54, p_market=0.50, threshold=0.03)
    assert result.direction == Direction.YES


def test_custom_threshold_higher():
    # With threshold=0.10, edge=0.07 should give NONE
    result = compute_edge(p_model=0.57, p_market=0.50, threshold=0.10)
    assert result.direction == Direction.NONE


# --- Boundary values ---

def test_zero_edge():
    result = compute_edge(p_model=0.50, p_market=0.50)
    assert result.direction == Direction.NONE
    assert result.edge == 0.0


def test_max_possible_edge():
    result = compute_edge(p_model=1.0, p_market=0.0)
    assert result.edge == 1.0
    assert result.direction == Direction.YES


# --- Invalid inputs raise ValueError ---

def test_invalid_p_model_above_one():
    with pytest.raises(ValueError, match="p_model"):
        compute_edge(p_model=1.5, p_market=0.5)


def test_invalid_p_model_below_zero():
    with pytest.raises(ValueError, match="p_model"):
        compute_edge(p_model=-0.1, p_market=0.5)


def test_invalid_p_market_above_one():
    with pytest.raises(ValueError, match="p_market"):
        compute_edge(p_model=0.5, p_market=1.2)


def test_invalid_p_market_below_zero():
    with pytest.raises(ValueError, match="p_market"):
        compute_edge(p_model=0.5, p_market=-0.05)
