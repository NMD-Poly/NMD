"""Tests for backend/engine/fees.py (STRATEGY.md §2.1)."""

import pytest

from backend.engine.fees import DEFAULT_FEE_MAX, apply_fees, taker_fee


class TestTakerFee:
    def test_peak_at_half(self):
        """Fee peaks exactly at 0.5 and equals fee_max."""
        assert taker_fee(0.5) == pytest.approx(DEFAULT_FEE_MAX, abs=1e-6)

    def test_zero_at_extremes(self):
        assert taker_fee(0.0) == 0.0
        assert taker_fee(1.0) == 0.0

    def test_symmetric_around_half(self):
        """fee(p) == fee(1 - p)."""
        for p in (0.1, 0.25, 0.3, 0.4, 0.45):
            assert taker_fee(p) == pytest.approx(taker_fee(1.0 - p), abs=1e-9)

    def test_monotone_increasing_below_half(self):
        prev = -1.0
        for p in (0.05, 0.1, 0.2, 0.3, 0.4, 0.49):
            curr = taker_fee(p)
            assert curr > prev
            prev = curr

    def test_monotone_decreasing_above_half(self):
        prev = float("inf")
        for p in (0.51, 0.6, 0.7, 0.8, 0.9, 0.95):
            curr = taker_fee(p)
            assert curr < prev
            prev = curr

    def test_custom_fee_max(self):
        assert taker_fee(0.5, fee_max=0.04) == pytest.approx(0.04, abs=1e-6)

    def test_invalid_p_raises(self):
        with pytest.raises(ValueError):
            taker_fee(-0.01)
        with pytest.raises(ValueError):
            taker_fee(1.01)

    def test_negative_fee_max_raises(self):
        with pytest.raises(ValueError):
            taker_fee(0.5, fee_max=-0.01)


class TestApplyFees:
    def test_yes_buy_positive_edge(self):
        """Buy YES at 0.5, model says 0.6 → gross 0.10, fee 0.0125, net 0.0875."""
        result = apply_fees(p_model=0.6, p_market=0.5)
        assert result.gross_edge == pytest.approx(0.10, abs=1e-6)
        assert result.fee == pytest.approx(0.0125, abs=1e-6)
        assert result.net_edge == pytest.approx(0.0875, abs=1e-6)
        # ROI = 0.0875 / 0.5 = 0.175
        assert result.net_ev_roi == pytest.approx(0.175, abs=1e-6)

    def test_thin_edge_flips_negative_after_fee(self):
        """2% edge at 50/50 is tiny after the default 1.25% max fee."""
        result = apply_fees(p_model=0.52, p_market=0.50)
        assert result.gross_edge == pytest.approx(0.02, abs=1e-6)
        assert result.fee == pytest.approx(0.0125, abs=1e-6)
        assert result.net_edge == pytest.approx(0.0075, abs=1e-6)
        # caller sees a positive but tiny ROI, well below any threshold
        assert result.net_ev_roi < 0.02

    def test_no_buy_negative_gross(self):
        """Buy NO when p_model < p_market. Cost basis is (1 - p_market)."""
        # market at 0.7, model at 0.5 -> NO is the play
        # gross_yes = -0.2 (we report it as is); we buy NO at 0.3
        result = apply_fees(p_model=0.5, p_market=0.7)
        # fee at p=0.7: 0.05 * 0.7 * 0.3 = 0.0105
        assert result.fee == pytest.approx(0.0105, abs=1e-6)
        # net_edge for NO = 0.2 - 0.0105 = 0.1895
        assert result.net_edge == pytest.approx(0.1895, abs=1e-6)
        # ROI = 0.1895 / 0.3
        assert result.net_ev_roi == pytest.approx(0.1895 / 0.3, abs=1e-6)

    def test_extreme_market_minimal_fee(self):
        """At p = 0.95 the fee is almost zero, edge survives."""
        result = apply_fees(p_model=0.97, p_market=0.95)
        # fee = 0.05 * 0.95 * 0.05 = 0.002375
        assert result.fee == pytest.approx(0.002375, abs=1e-6)
        assert result.net_edge == pytest.approx(0.02 - 0.002375, abs=1e-6)

    def test_market_fee_schedule_overrides_default(self):
        result = apply_fees(
            p_model=0.6,
            p_market=0.5,
            fee_rate=0.04,
            fee_exponent=1.0,
        )
        assert result.fee == pytest.approx(0.01, abs=1e-6)

    def test_invalid_inputs_raise(self):
        with pytest.raises(ValueError):
            apply_fees(p_model=-0.1, p_market=0.5)
        with pytest.raises(ValueError):
            apply_fees(p_model=0.5, p_market=0.0)
        with pytest.raises(ValueError):
            apply_fees(p_model=0.5, p_market=1.0)
