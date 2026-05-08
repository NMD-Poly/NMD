"""Unit tests for backend/engine/ev.py."""

import pytest
from backend.engine.ev import (
    compute_ev,
    ev_threshold_for_horizon,
    horizon_label,
    kelly_safety_for_horizon,
)


class TestHorizonHelpers:
    def test_label_expiring(self):
        assert horizon_label(5) == "EXPIRES TODAY"

    def test_label_short(self):
        assert horizon_label(48) == "SHORT"

    def test_label_medium(self):
        assert horizon_label(100) == "MEDIUM"

    def test_label_long(self):
        assert horizon_label(400) == "LONG"

    def test_threshold_expiring(self):
        assert ev_threshold_for_horizon(4) == float("inf")

    def test_threshold_short(self):
        assert ev_threshold_for_horizon(24) == 0.12

    def test_threshold_medium(self):
        assert ev_threshold_for_horizon(96) == 0.09

    def test_threshold_long(self):
        assert ev_threshold_for_horizon(200) == 0.07

    def test_kelly_safety_short(self):
        assert kelly_safety_for_horizon(24) == 0.15

    def test_kelly_safety_medium(self):
        assert kelly_safety_for_horizon(100) == 0.20

    def test_kelly_safety_long(self):
        assert kelly_safety_for_horizon(300) == 0.25


class TestComputeEV:
    def test_positive_edge_yes_direction(self):
        result = compute_ev(0.70, 0.55, 200)
        assert result.ev_yes == pytest.approx(0.15, abs=1e-4)
        assert result.ev_roi > 0
        assert result.horizon_label == "MEDIUM"

    def test_ev_roi_formula(self):
        # ev_roi = edge / p_market for YES side
        result = compute_ev(0.70, 0.55, 200)
        expected_roi = (0.70 - 0.55) / 0.55
        assert result.ev_roi == pytest.approx(expected_roi, abs=1e-4)

    def test_no_direction_roi_uses_no_price(self):
        # p_model < p_market → NO signal → ROI = (p_market - p_model) / (1 - p_market)
        result = compute_ev(0.30, 0.55, 200)
        expected_roi = (0.55 - 0.30) / (1 - 0.55)
        assert result.ev_roi == pytest.approx(expected_roi, abs=1e-4)

    def test_exceeds_threshold_long_horizon(self):
        # EV_ROI = 0.15/0.55 ≈ 27% > 7% threshold for long horizon
        result = compute_ev(0.70, 0.55, 720)
        assert result.exceeds_threshold is True
        assert result.ev_threshold == 0.07

    def test_below_threshold_short_horizon(self):
        # Same edge but short horizon needs 12% — 27% ROI still exceeds it
        # Use a tiny edge that clears 7% but not 12%
        result = compute_ev(0.60, 0.55, 24)  # edge=0.05, ROI=0.09 < 0.12
        assert result.ev_threshold == 0.12
        assert result.exceeds_threshold is False

    def test_expiring_market_never_exceeds(self):
        result = compute_ev(0.95, 0.05, 3)
        assert result.exceeds_threshold is False
        assert result.ev_threshold == float("inf")

    def test_invalid_p_model(self):
        with pytest.raises(ValueError):
            compute_ev(1.5, 0.5, 100)

    def test_invalid_p_market_zero(self):
        with pytest.raises(ValueError):
            compute_ev(0.5, 0.0, 100)

    def test_ev_no_equals_negative_ev_yes(self):
        result = compute_ev(0.70, 0.55, 200)
        assert result.ev_no == pytest.approx(-result.ev_yes, abs=1e-4)
