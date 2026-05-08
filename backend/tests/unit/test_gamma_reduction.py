"""Tests for backend/engine/gamma_reduction.py (STRATEGY.md §2.2)."""

import math
import pytest

from backend.engine.gamma_reduction import gamma_factor, reduce_size


class TestGammaFactor:
    def test_full_horizon_no_reduction(self):
        assert gamma_factor(168.0, 168.0) == 1.0

    def test_half_horizon_sqrt_half(self):
        assert gamma_factor(84.0, 168.0) == pytest.approx(math.sqrt(0.5), abs=1e-6)

    def test_quarter_horizon_one_half(self):
        assert gamma_factor(42.0, 168.0) == pytest.approx(0.5, abs=1e-6)

    def test_documentation_example(self):
        """STRATEGY says: 168h horizon, 24h remaining → ≈ 0.378."""
        f = gamma_factor(24.0, 168.0)
        assert f == pytest.approx(math.sqrt(24.0 / 168.0), abs=1e-6)
        # 100 * f ≈ 37.80
        assert round(100.0 * f, 2) == pytest.approx(37.80, abs=0.01)

    def test_zero_remaining_collapses(self):
        assert gamma_factor(0.0, 168.0) == 0.0

    def test_negative_remaining_collapses(self):
        """Past-expiry guard."""
        assert gamma_factor(-1.0, 168.0) == 0.0

    def test_remaining_exceeds_initial_clamped_to_one(self):
        """Edge case: caller passed swapped arguments or the clock drifted."""
        assert gamma_factor(200.0, 168.0) == 1.0

    def test_invalid_initial_raises(self):
        with pytest.raises(ValueError):
            gamma_factor(10.0, 0.0)
        with pytest.raises(ValueError):
            gamma_factor(10.0, -5.0)

    def test_monotone_in_remaining(self):
        """Factor must be non-decreasing as remaining grows."""
        prev = -1.0
        for r in (0.0, 1.0, 24.0, 84.0, 168.0):
            curr = gamma_factor(r, 168.0)
            assert curr >= prev
            prev = curr


class TestReduceSize:
    def test_full_horizon_keeps_full_size(self):
        assert reduce_size(100.0, 168.0, 168.0) == 100.0

    def test_quarter_horizon_halves_size(self):
        assert reduce_size(100.0, 42.0, 168.0) == 50.0

    def test_zero_size_stays_zero(self):
        assert reduce_size(0.0, 24.0, 168.0) == 0.0

    def test_zero_remaining_zero_size(self):
        assert reduce_size(100.0, 0.0, 168.0) == 0.0

    def test_negative_size_raises(self):
        with pytest.raises(ValueError):
            reduce_size(-10.0, 24.0, 168.0)
