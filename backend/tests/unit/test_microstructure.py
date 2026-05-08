"""Tests for backend/engine/microstructure.py (STRATEGY.md §1.3)."""

import pytest

from backend.data.clob import BookLevel, OrderBook
from backend.engine.microstructure import (
    THIN_BOOK_SIZE_USD,
    compute_metrics,
    compute_obi,
    compute_slippage,
    compute_vamp,
)


def make_book(bids: list[tuple[float, float]], asks: list[tuple[float, float]]) -> OrderBook:
    """Helper: build an OrderBook from price/size tuples."""
    return OrderBook(
        token_id="test",
        bids=[BookLevel(p, s) for p, s in bids],
        asks=[BookLevel(p, s) for p, s in asks],
    )


class TestOBI:
    def test_balanced_book_zero(self):
        b = make_book([(0.49, 100)], [(0.51, 100)])
        assert compute_obi(b) == 0.0

    def test_bid_heavy_positive(self):
        """Buyers stacked thicker → OBI > 0 (price about to rise)."""
        b = make_book([(0.49, 300)], [(0.51, 100)])
        # (300 - 100) / 400 = 0.5
        assert compute_obi(b) == pytest.approx(0.5, abs=1e-6)

    def test_ask_heavy_negative(self):
        b = make_book([(0.49, 50)], [(0.51, 200)])
        # (50 - 200) / 250 = -0.6
        assert compute_obi(b) == pytest.approx(-0.6, abs=1e-6)

    def test_empty_book_zero(self):
        b = make_book([], [])
        assert compute_obi(b) == 0.0

    def test_extreme_imbalance_close_to_one(self):
        b = make_book([(0.49, 1000)], [(0.51, 1)])
        assert compute_obi(b) > 0.99


class TestVAMP:
    def test_balanced_equal_to_mid(self):
        b = make_book([(0.49, 100)], [(0.51, 100)])
        # (0.49 * 100 + 0.51 * 100) / 200 = 0.50
        assert compute_vamp(b) == pytest.approx(0.50, abs=1e-6)

    def test_ask_heavy_leans_toward_bid(self):
        """Big ask wall → VAMP closer to bid (no resistance below)."""
        b = make_book([(0.49, 100)], [(0.51, 900)])
        # vamp = (0.49 * 900 + 0.51 * 100) / 1000 = (441 + 51) / 1000 = 0.492
        assert compute_vamp(b) == pytest.approx(0.492, abs=1e-6)
        assert compute_vamp(b) < 0.50

    def test_bid_heavy_leans_toward_ask(self):
        b = make_book([(0.49, 900)], [(0.51, 100)])
        # vamp = (0.49 * 100 + 0.51 * 900) / 1000 = (49 + 459) / 1000 = 0.508
        assert compute_vamp(b) == pytest.approx(0.508, abs=1e-6)
        assert compute_vamp(b) > 0.50

    def test_empty_book_returns_half(self):
        assert compute_vamp(make_book([], [])) == 0.5

    def test_one_sided_book_returns_that_side(self):
        b = make_book([], [(0.51, 100)])
        assert compute_vamp(b) == 0.51


class TestSlippage:
    def test_yes_buy_pays_ask_minus_vamp(self):
        b = make_book([(0.49, 100)], [(0.51, 900)])
        # vamp ≈ 0.492; best_ask = 0.51 → slip = 0.018
        slip = compute_slippage(b, "YES")
        assert slip == pytest.approx(0.51 - compute_vamp(b), abs=1e-6)

    def test_no_buy_pays_vamp_minus_bid(self):
        b = make_book([(0.49, 900)], [(0.51, 100)])
        slip = compute_slippage(b, "NO")
        assert slip == pytest.approx(compute_vamp(b) - 0.49, abs=1e-6)

    def test_empty_side_zero_slippage(self):
        assert compute_slippage(make_book([], []), "YES") == 0.0

    def test_invalid_side_raises(self):
        with pytest.raises(ValueError):
            compute_slippage(make_book([(0.49, 1)], [(0.51, 1)]), "BUY")


class TestComputeMetricsBundle:
    def test_thin_book_flagged(self):
        # bid_usd = 0.49 * 50 = 24.5, ask_usd = 0.51 * 50 = 25.5 → both below 50
        b = make_book([(0.49, 50)], [(0.51, 50)])
        m = compute_metrics(b)
        assert m.is_thin is True

    def test_thick_book_not_flagged(self):
        # bid_usd = 0.49 * 500 = 245, ask_usd = 0.51 * 500 = 255 → both above 50
        b = make_book([(0.49, 500)], [(0.51, 500)])
        m = compute_metrics(b)
        assert m.is_thin is False

    def test_one_thin_side_still_flags(self):
        b = make_book([(0.49, 1000)], [(0.51, 5)])  # ask_usd ≈ 2.55
        m = compute_metrics(b)
        assert m.is_thin is True

    def test_metrics_have_full_snapshot(self):
        b = make_book([(0.49, 100)], [(0.51, 100)])
        m = compute_metrics(b)
        assert m.best_bid == 0.49
        assert m.best_ask == 0.51
        assert m.spread == pytest.approx(0.02, abs=1e-9)
        assert m.bid_size == 100
        assert m.ask_size == 100
        assert m.obi == 0.0
        assert m.vamp == 0.50

    def test_thin_threshold_constant_used(self):
        """Smoke test that the constant is what the strategy says ($50)."""
        assert THIN_BOOK_SIZE_USD == 50.0
