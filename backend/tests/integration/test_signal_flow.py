"""End-to-end integration tests for POST /api/signals (STRATEGY.md §5).

Verifies the new payload — fees, gamma factor, OBI/VAMP, polymarket deep link,
blocked reasons — exactly as the frontend will see them. CLOB orderbook is
mocked at the http layer so the test is hermetic.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.data.clob import BookLevel, OrderBook
from backend.db import ensure_signal_history_table, get_db
from backend.engine.anomaly import AdamsGapResult
from backend.engine.tweet_count import TweetCountResult
from backend.main import app
from backend.routes import count_signals
from backend.scripts.evaluate_gonogo import load_samples_from_connection


def _set_process_timezone(tz_name: str) -> str | None:
    previous_tz = os.environ.get("TZ")
    os.environ["TZ"] = tz_name
    if hasattr(time, "tzset"):
        time.tzset()
    return previous_tz


def _restore_process_timezone(previous_tz: str | None) -> None:
    if previous_tz is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = previous_tz
    if hasattr(time, "tzset"):
        time.tzset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class TestSignalsBasic:
    def test_basic_yes_signal_no_token(self, client):
        """Without token_id the response carries fee + gamma but no microstructure."""
        resp = client.post("/api/signals", json={
            "p_model": 0.62,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
        })
        assert resp.status_code == 200
        body = resp.json()

        assert body["direction"] == "YES"
        assert body["edge"] == pytest.approx(0.12, abs=1e-4)
        # default fallback fee at p=0.5 is 0.05 * 0.5 * 0.5 = 0.0125
        assert body["fee"] == pytest.approx(0.0125, abs=1e-4)
        # net edge = 0.12 - 0.0125 = 0.1075
        assert body["net_edge"] == pytest.approx(0.1075, abs=1e-4)
        # ev_roi_net = 0.1075 / 0.5 = 0.215
        assert body["ev_roi_net"] == pytest.approx(0.215, abs=1e-4)
        # gamma factor = 1.0 (initial == current horizon)
        assert body["gamma_factor"] == 1.0
        assert body["size_final"] == body["recommended_size"]
        assert body["microstructure"] is None
        assert body["polymarket_url"] is None
        assert body["blocked_reason"] is None

    def test_gamma_decay_applied(self, client):
        """initial=168h, remaining=42h → gamma factor 0.5, size halved."""
        resp = client.post("/api/signals", json={
            "p_model": 0.62,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 42,
            "initial_horizon_hours": 168,
        })
        body = resp.json()
        assert body["gamma_factor"] == pytest.approx(0.5, abs=1e-4)
        assert body["size_final"] == pytest.approx(body["recommended_size"] * 0.5, abs=0.01)

    def test_polymarket_url_from_slug(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 0.55,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
            "market_slug": "will-musk-tweet-doge",
        })
        body = resp.json()
        assert body["polymarket_url"] == "https://polymarket.com/event/will-musk-tweet-doge"

    def test_polymarket_url_from_market_id_fallback(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 0.55,
            "p_market": 0.50,
            "bankroll": 1000,
            "horizon_hours": 168,
            "market_id": "0xabc123",
        })
        body = resp.json()
        assert body["polymarket_url"] == "https://polymarket.com/market/0xabc123"

    def test_invalid_probability_returns_422(self, client):
        resp = client.post("/api/signals", json={
            "p_model": 1.5,
            "p_market": 0.5,
            "bankroll": 1000,
            "horizon_hours": 168,
        })
        assert resp.status_code == 422


class TestSignalsWithBook:
    """token_id triggers book fetch; we mock fetch_book to control the book."""

    def _mock_fetch(self, book: OrderBook):
        async def _fake(_token_id: str) -> OrderBook:
            return book
        return _fake

    def test_thick_book_passes_through(self, client):
        book = OrderBook(
            token_id="t1",
            bids=[BookLevel(0.49, 500)],
            asks=[BookLevel(0.51, 500)],
        )
        with patch("backend.routes.signals.fetch_book", side_effect=self._mock_fetch(book)):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        body = resp.json()
        assert body["direction"] == "YES"
        m = body["microstructure"]
        assert m is not None
        assert m["obi"] == pytest.approx(0.0, abs=1e-6)
        assert m["vamp"] == pytest.approx(0.5, abs=1e-6)
        assert m["is_thin"] is False
        # slippage = ask - vamp = 0.01
        assert m["slippage"] == pytest.approx(0.01, abs=1e-6)
        assert body["blocked_reason"] is None

    def test_thin_book_blocks(self, client):
        # bid_usd = 0.49 * 5 = 2.45; ask_usd = 0.51 * 5 = 2.55 → both < $50
        book = OrderBook(
            token_id="t1",
            bids=[BookLevel(0.49, 5)],
            asks=[BookLevel(0.51, 5)],
        )
        with patch("backend.routes.signals.fetch_book", side_effect=self._mock_fetch(book)):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        body = resp.json()
        assert body["blocked_reason"] == "BOOK_TOO_THIN"
        assert body["direction"] == "NONE"

    def test_book_fetch_failure_does_not_500(self, client):
        async def _boom(_token_id: str):
            raise RuntimeError("network down")

        with patch("backend.routes.signals.fetch_book", side_effect=_boom):
            resp = client.post("/api/signals", json={
                "p_model": 0.62,
                "p_market": 0.50,
                "bankroll": 1000,
                "horizon_hours": 168,
                "token_id": "t1",
            })
        # Even when CLOB is down we still produce the math-only signal.
        assert resp.status_code == 200
        assert resp.json()["microstructure"] is None


class TestCountSignalsMissingMarketPrice:
    def test_zero_market_price_returns_null_market_dependent_fields(self, client):
        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=10):
            resp = client.post("/api/count-signals", json={
                "market_id": "monthly-unknown-price",
                "question": "Will Elon Musk post 10-20 tweets in May 2026?",
                "close_date": "2026-06-01T00:00:00Z",
                "start_date": "2026-05-01T00:00:00Z",
                "p_market": 0.0,
                "bankroll": 1000,
            })

        assert resp.status_code == 200
        body = resp.json()
        assert body["p_model"] is not None
        assert body["p_final"] == pytest.approx(body["p_model"])
        assert body["p_market"] is None
        assert body["edge"] is None
        assert body["direction"] == "NONE"
        assert body["execution_mode"] == "paper_only"
        assert body["sizing_mode"] == "simulation"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0
        assert body["count_quality"] in ("ok", "degraded")
        assert body["tradeability"] == {
            "spread_ok": True,
            "depth_ok": True,
            "liquidity_ok": True,
            "book_ok": True,
            "slippage_ok": True,
        }


class TestCountSignalsQualityGuards:
    @pytest.mark.parametrize(
        ("question", "expected"),
        [
            ("Will Elon Musk post 240-259 tweets from Apr 28 to May 4?", (240, 259)),
            ("Will Elon Musk post 240+ tweets from Apr 28 to May 4?", (240, None)),
            ("Will Elon Musk post <40 tweets from Apr 28 to May 4?", (0, 39)),
            ("Will Elon tweet between 40 and 49 times?", (40, 49)),
            ("Will Elon tweet 90-104 times July 4-11?", (90, 104)),
            ("Will Elon tweet less than 100 times May 2-9?", (0, 99)),
            ("Will Elon tweet fewer than 40 posts?", (0, 39)),
            ("Will Elon tweet more than 299 times?", (300, None)),
            ("Will Elon tweet 600 or more times September 5-12?", (600, None)),
            ("Will Elon tweet 300+ times?", (300, None)),
        ],
    )
    def test_live_bracket_parser_supports_known_tweet_count_formats(self, question, expected):
        assert count_signals._parse_bracket(question) == expected

    def test_closed_legacy_less_than_question_returns_diagnostic_response(self, client):
        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=54):
            resp = client.post(
                "/api/count-signals",
                json={
                    "market_id": "closed-less-than-market",
                    "question": "Will Elon tweet less than 100 times April 11-18?",
                    "close_date": "2026-04-18T00:00:00Z",
                    "start_date": "2026-04-11T00:00:00Z",
                    "p_market": 0.50,
                    "bankroll": 1000,
                    "closed": True,
                    "resolved": True,
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["bracket"] == "<100"
        assert body["bracket_min"] == 0
        assert body["bracket_max"] == 99
        assert body["window_status"] == "closed"
        assert body["direction"] == "NONE"
        assert "market_closed" in body["blocked_reasons"]

    def test_pre_start_window_uses_prior_preview_without_xtracker_or_history(self, client, monkeypatch, tmp_path):
        count_signals._COUNT_CACHE.clear()
        db_path = tmp_path / "prestart_history.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        prestart_client = TestClient(app)
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "pre-start-market",
            "question": "Will Elon Musk post 50-60 tweets from June 5 to June 12, 2026?",
            "close_date": (now + timedelta(days=9)).isoformat(),
            "start_date": (now + timedelta(days=2)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "pre-start-market",
        }

        with patch("backend.routes.count_signals.fetch_tweet_count") as fetch_count:
            resp = prestart_client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        fetch_count.assert_not_called()
        body = resp.json()
        assert body["window_status"] == "not_started"
        assert body["hours_until_start"] > 0
        assert body["tweets_so_far"] == 0
        assert body["xtracker_raw"] == 0
        assert body["count_source"] == "prior"
        assert body["p_market"] is None
        assert body["edge"] is None
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False
        assert body["blocked_reasons"] == ["window_not_started"]

        history = prestart_client.get(
            "/api/signal-history",
            params={"market_id": "pre-start-market", "bracket": "50-60"},
        )
        assert history.status_code == 200
        assert history.json() == []

    def test_missing_start_date_marks_degraded_and_blocks_entry(self, client):
        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=120):
            resp = client.post("/api/count-signals", json={
                "market_id": "missing-start-date",
                "question": "Will Elon Musk post 100-139 tweets in May 2026?",
                "close_date": "2026-06-01T00:00:00Z",
                "start_date": None,
                "p_market": 0.45,
                "bankroll": 1000,
            })

        assert resp.status_code == 200
        body = resp.json()
        assert body["count_quality"] == "degraded"
        assert body["degrade_reason"] == "missing_window_bounds"
        assert body["direction"] == "NONE"
        assert "degraded_count" in body["blocked_reasons"]
        assert "missing_window_bounds" in body["blocked_reasons"]
        assert body["is_actionable"] is False
        assert body["ev_threshold"] is None
        assert body["size_final"] == 0.0

    def test_closed_market_status_blocks_action_but_keeps_xtracker_count(self, client):
        count_signals._COUNT_CACHE.clear()
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "closed-sub-bracket",
            "question": "Will Elon Musk post 40-59 tweets from May 29 to June 5, 2026?",
            "close_date": (now + timedelta(hours=48)).isoformat(),
            "start_date": (now - timedelta(hours=120)).isoformat(),
            "p_market": 0.0,
            "bankroll": 1000,
            "slug": "closed-sub-bracket",
            "closed": True,
            "accepting_orders": False,
            "is_tradable": False,
        }

        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=54) as fetch_count:
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        fetch_count.assert_called_once()
        body = resp.json()
        assert body["count_source"] == "xtracker_posts"
        assert body["tweets_so_far"] == 54
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False
        assert "market_closed" in body["blocked_reasons"]
        assert "orders_closed" in body["blocked_reasons"]

    def test_live_closed_sub_bracket_still_reports_xtracker_count(self, client):
        count_signals._COUNT_CACHE.clear()
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "june-9-closed-low-bracket",
            "question": "Will Elon Musk post 0-19 tweets from June 9 to June 16, 2026?",
            "close_date": (now + timedelta(hours=48)).isoformat(),
            "start_date": (now - timedelta(hours=120)).isoformat(),
            "p_market": 0.0,
            "bankroll": 1000,
            "slug": "june-9-live-event",
            "closed": True,
            "accepting_orders": False,
            "is_tradable": False,
        }

        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=122) as fetch_count:
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        fetch_count.assert_called_once()
        body = resp.json()
        assert body["window_status"] == "live"
        assert body["count_source"] == "xtracker_posts"
        assert body["tweets_so_far"] == 122
        assert body["xtracker_raw"] == 122
        assert body["xtracker_corrected"] == 122
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False
        assert "market_closed" in body["blocked_reasons"]
        assert "orders_closed" in body["blocked_reasons"]

    def test_wide_spread_blocks_signal_even_with_positive_edge(self, client):
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "wide-spread-block",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "wide-spread-block",
            "best_bid": 0.42,
            "best_ask": 0.51,
            "volume_24h": 50000,
        }
        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["tradeability"]["spread_ok"] is False
        assert "wide_spread" in body["blocked_reasons"]
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False
        assert body["size_final"] == 0.0

    def test_clob_book_failure_blocks_action_without_500(self, client):
        count_signals._COUNT_CACHE.clear()
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "book-failure-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "book-failure-market",
            "token_id": "token-1",
            "volume_24h": 50000,
        }

        async def _boom(_token_id: str):
            raise RuntimeError("network down")

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", side_effect=_boom),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["tradeability"]["book_ok"] is False
        assert body["tradeability"]["depth_ok"] is False
        assert "book_unavailable" in body["blocked_reasons"]
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False

    def test_clob_thin_book_blocks_otherwise_valid_signal(self, client):
        count_signals._COUNT_CACHE.clear()
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "thin-book-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "thin-book-market",
            "token_id": "token-1",
            "volume_24h": 50000,
        }
        book = OrderBook(
            token_id="token-1",
            bids=[BookLevel(0.49, 5)],
            asks=[BookLevel(0.51, 5)],
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=book),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["microstructure"] is not None
        assert body["microstructure"]["is_thin"] is True
        assert body["tradeability"]["depth_ok"] is False
        assert "low_depth" in body["blocked_reasons"]
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False


class TestCountSignalsNetEvGate:
    @staticmethod
    def _payload(market_id: str, p_market: float) -> dict[str, object]:
        now = datetime.now(timezone.utc)
        return {
            "market_id": market_id,
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": p_market,
            "bankroll": 1000,
            "slug": market_id,
        }

    @staticmethod
    def _liquid_book() -> OrderBook:
        return OrderBook(
            token_id="token-no",
            bids=[BookLevel(0.49, 500)],
            asks=[BookLevel(0.51, 500)],
        )

    @staticmethod
    def _count_result(p_model: float) -> TweetCountResult:
        return TweetCountResult(
            tweets_so_far=50,
            hours_elapsed=24.0,
            hours_remaining=96.0,
            effective_elapsed=120.0,
            effective_remaining=0.0,
            rate_per_hour=1.0,
            expected_total=146.0,
            p_model=p_model,
            ci_low=80.0,
            ci_high=160.0,
            model_alpha=10.0,
            model_beta=10.0,
        )

    def test_count_signal_net_ev_below_threshold_blocks_signal_and_size(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("thin-net-edge-market", 0.50)

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.515),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["edge"] == pytest.approx(0.015, abs=1e-6)
        assert body["ev_roi_net"] < body["ev_threshold"]
        assert body["direction"] == "NONE"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0

    def test_count_signal_early_empty_window_blocks_signal_and_size(self, client):
        count_signals._COUNT_CACHE.clear()
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "early-empty-window-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 6, 2026?",
            "close_date": (now + timedelta(hours=167)).isoformat(),
            "start_date": (now - timedelta(hours=1)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "early-empty-window-market",
        }
        early_empty_result = TweetCountResult(
            tweets_so_far=0,
            hours_elapsed=1.0,
            hours_remaining=167.0,
            effective_elapsed=1.0,
            effective_remaining=167.0,
            rate_per_hour=1.0,
            expected_total=168.0,
            p_model=0.80,
            ci_low=120.0,
            ci_high=220.0,
            model_alpha=10.0,
            model_beta=10.0,
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=0),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=early_empty_result,
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        expected_weight = early_empty_result.effective_elapsed / (
            early_empty_result.effective_elapsed + early_empty_result.effective_remaining
        )
        expected_p_final = (
            expected_weight * early_empty_result.p_model
            + (1.0 - expected_weight) * payload["p_market"]
        )
        assert body["p_final"] == pytest.approx(expected_p_final, abs=1e-4)
        assert body["edge"] == pytest.approx(expected_p_final - payload["p_market"], abs=1e-4)
        assert body["ev_roi_net"] < body["ev_threshold"]
        assert body["tweets_so_far"] == 0
        assert body["direction"] == "NONE"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0

    def test_count_signal_net_ev_above_threshold_allows_marginal_no_signal_with_size(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("large-no-edge-market", 0.50)
        payload["token_id"] = "token-no"

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=self._liquid_book()),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.36),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert abs(body["p_final"] - body["p_market"]) <= 0.15
        assert body["ev_roi_net"] >= body["ev_threshold"]
        assert body["direction"] == "NO"
        assert body["kelly_fraction"] > 0
        assert body["recommended_size"] > 0
        assert body["size_final"] > 0

    def test_count_signal_caps_size_final_at_10pct_bankroll(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("capped-no-market", 0.12)
        payload["token_id"] = "token-no"

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=self._liquid_book()),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.0),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["direction"] == "NO"
        assert body["recommended_size"] > payload["bankroll"] * 0.10
        assert body["size_final"] == pytest.approx(payload["bankroll"] * 0.10)

    def test_count_signal_price_floor_blocks_longshots(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("price-floor-market", 0.02)

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.12),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["ev_roi_net"] >= body["ev_threshold"]
        assert body["direction"] == "NONE"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0

    def test_count_signal_hubris_cap_blocks_large_disagreement(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("hubris-cap-market", 0.50)

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.76),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert abs(body["p_final"] - body["p_market"]) > 0.15
        assert body["ev_roi_net"] >= body["ev_threshold"]
        assert body["direction"] == "NONE"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0

    def test_count_signal_adams_gap_blocks_otherwise_valid_signal(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("adams-blocked-market", 0.50)
        adams_block = AdamsGapResult(
            active=True,
            spike_ratio=6.0,
            short_volume=600.0,
            long_volume=100.0,
            minutes_since_tweet=None,
            reason="INSIDER_RISK",
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=self._count_result(0.70),
            ),
            patch("backend.routes.count_signals.adams_gap", return_value=adams_block),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["ev_roi_net"] >= body["ev_threshold"]
        assert body["adams_gap_active"] is True
        assert body["adams_gap_reason"] == "INSIDER_RISK"
        assert body["direction"] == "NONE"
        assert body["kelly_fraction"] == 0.0
        assert body["recommended_size"] == 0.0
        assert body["size_final"] == 0.0

    def test_count_signal_linear_pool_weight_zero_blocks_false_edge(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("linear-pool-w0", 0.50)
        early_result = TweetCountResult(
            tweets_so_far=5,
            hours_elapsed=0.5,
            hours_remaining=119.5,
            effective_elapsed=0.0,
            effective_remaining=120.0,
            rate_per_hour=1.0,
            expected_total=120.0,
            p_model=0.92,
            ci_low=90.0,
            ci_high=150.0,
            model_alpha=10.0,
            model_beta=10.0,
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=5),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=early_result,
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["p_final"] == pytest.approx(payload["p_market"], abs=1e-6)
        assert body["edge"] == pytest.approx(0.0, abs=1e-6)
        assert body["direction"] == "NONE"
        assert body["size_final"] == 0.0

    def test_count_signal_linear_pool_weight_one_matches_model(self, client):
        count_signals._COUNT_CACHE.clear()
        payload = self._payload("linear-pool-w1", 0.50)
        mature_result = TweetCountResult(
            tweets_so_far=120,
            hours_elapsed=120.0,
            hours_remaining=0.0,
            effective_elapsed=120.0,
            effective_remaining=0.0,
            rate_per_hour=1.0,
            expected_total=120.0,
            p_model=0.70,
            ci_low=90.0,
            ci_high=150.0,
            model_alpha=10.0,
            model_beta=10.0,
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=120),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=mature_result,
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["p_final"] == pytest.approx(mature_result.p_model, abs=1e-6)
        assert body["edge"] == pytest.approx(mature_result.p_model - payload["p_market"], abs=1e-6)


class TestCountSignalsXtrackerCorrection:
    def test_applies_single_source_correction_and_caches_raw_count(self, client):
        count_signals._COUNT_CACHE.clear()
        expected = count_signals.apply_count_correction(113)

        payload = {
            "market_id": "correction-market",
            "question": "Will Elon Musk post 100-119 tweets in May 2026?",
            "close_date": "2026-06-01T00:00:00Z",
            "start_date": "2026-05-01T00:00:00Z",
            "p_market": 0.0,
            "bankroll": 1000,
            "slug": "correction-market",
        }

        with patch(
            "backend.routes.count_signals.fetch_tweet_count",
            return_value=113,
        ) as fetch_count:
            first = client.post("/api/count-signals", json=payload)
            second = client.post("/api/count-signals", json=payload)

        assert first.status_code == 200
        assert second.status_code == 200
        assert fetch_count.await_count == 1

        body = first.json()
        assert body["xtracker_raw"] == 113
        assert body["xtracker_corrected"] == expected
        assert body["tweets_so_far"] == expected
        cached_body = second.json()
        assert cached_body["xtracker_corrected"] == expected
        assert cached_body["tweets_so_far"] == expected
        assert [entry[1] for entry in count_signals._COUNT_CACHE.values()] == [113]


class TestSignalHistory:
    def test_count_signal_logs_quote_snapshot_with_book_levels(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_quote_snapshot.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        count_signals._COUNT_CACHE.clear()
        client = TestClient(app)
        now = datetime.now(timezone.utc)
        book_observed_at = now - timedelta(seconds=7)
        book_timestamp = int(book_observed_at.timestamp())

        payload = {
            "market_id": "quote-snapshot-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "quote-snapshot-market",
            "token_id": "token-yes",
            "volume_24h": 50000,
            "collection_run_id": "collection-run-quote-1",
        }
        book = OrderBook(
            token_id="token-yes",
            bids=[BookLevel(price=0.49, size=100.0), BookLevel(price=0.48, size=50.0)],
            asks=[BookLevel(price=0.51, size=80.0), BookLevel(price=0.52, size=60.0)],
            market="condition-1",
            timestamp=str(book_timestamp),
            hash="book-hash",
            min_order_size="1",
            tick_size="0.01",
            last_trade_price=0.50,
        )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=book),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["signal_recorded_at"] is not None
        assert body["quote_snapshot_id"] is not None

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            row = conn.execute(
                """
                SELECT id, market_id, bracket, token_id, side, status, missing_reason,
                       best_bid, best_ask, spread, quote_age_ms,
                       bid_levels_json, ask_levels_json, book_timestamp, collected_at,
                       collection_run_id
                FROM signal_quote_snapshots
                WHERE market_id = ?
                """,
                ["quote-snapshot-market"],
            ).fetchone()
            history_row = conn.execute(
                """
                SELECT observed_at, collected_at, collection_run_id
                FROM signal_history
                WHERE market_id = ? AND bracket = ?
                """,
                ["quote-snapshot-market", "50-60"],
            ).fetchone()
        finally:
            db_dependency.close()

        assert row is not None
        assert row[0] == body["quote_snapshot_id"]
        assert row[1] == "quote-snapshot-market"
        assert row[2] == "50-60"
        assert row[3] == "token-yes"
        assert row[4] == "YES"
        assert row[5] == "ok"
        assert row[6] is None
        assert row[7] == pytest.approx(0.49)
        assert row[8] == pytest.approx(0.51)
        assert row[9] == pytest.approx(0.02)
        assert row[10] is not None and row[10] >= 0
        assert json.loads(row[11])[0] == {"price": 0.49, "size": 100.0}
        assert json.loads(row[12])[0] == {"price": 0.51, "size": 80.0}
        assert row[13] is not None
        assert row[14] is not None
        assert row[15] == "collection-run-quote-1"
        assert count_signals._as_utc(row[13]) == datetime.fromtimestamp(
            book_timestamp,
            timezone.utc,
        )
        quote_collected_at = count_signals._as_utc(row[14])
        assert quote_collected_at > count_signals._as_utc(row[13])
        assert 6 <= (quote_collected_at - count_signals._as_utc(row[13])).total_seconds() <= 30
        assert history_row is not None
        assert history_row[0] is not None
        assert history_row[1] is not None
        assert history_row[2] == "collection-run-quote-1"
        assert count_signals._as_utc(history_row[1]) >= count_signals._as_utc(history_row[0])

    def test_count_signal_logs_quote_snapshot_missing_book_status(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_quote_snapshot_missing.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        count_signals._COUNT_CACHE.clear()
        client = TestClient(app)
        now = datetime.now(timezone.utc)

        payload = {
            "market_id": "quote-snapshot-empty-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "quote-snapshot-empty-market",
            "token_id": "token-yes",
            "volume_24h": 50000,
        }
        empty_book = OrderBook(token_id="token-yes", bids=[], asks=[])

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=empty_book),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            row = conn.execute(
                """
                SELECT status, missing_reason, best_bid, best_ask,
                       bid_levels_json, ask_levels_json
                FROM signal_quote_snapshots
                WHERE market_id = ?
                """,
                ["quote-snapshot-empty-market"],
            ).fetchone()
        finally:
            db_dependency.close()

        assert row is not None
        assert row[0] == "missing"
        assert row[1] == "book_empty"
        assert row[2] is None
        assert row[3] is None
        assert row[4] == "[]"
        assert row[5] == "[]"

    def test_count_signal_missing_token_blocks_actionability_and_records_reason(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_quote_snapshot_missing_token.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        count_signals._COUNT_CACHE.clear()
        client = TestClient(app)
        now = datetime.now(timezone.utc)

        payload = {
            "market_id": "quote-snapshot-missing-token-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "quote-snapshot-missing-token-market",
            "volume_24h": 50000,
        }

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200
        body = resp.json()
        assert body["direction"] == "NONE"
        assert body["is_actionable"] is False
        assert body["tradeability"]["book_ok"] is False
        assert "book_unavailable" in body["blocked_reasons"]

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            row = conn.execute(
                """
                SELECT status, missing_reason
                FROM signal_quote_snapshots
                WHERE market_id = ?
                """,
                ["quote-snapshot-missing-token-market"],
            ).fetchone()
        finally:
            db_dependency.close()

        assert row is not None
        assert row[0] == "missing"
        assert row[1] == "missing_token_id"

    def test_count_signal_dedup_returns_durable_source_link_for_paper_trade(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_history_dedup_source_link.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        count_signals._COUNT_CACHE.clear()
        client = TestClient(app)
        now = datetime.now(timezone.utc)
        payload = {
            "market_id": "dedup-source-link-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "dedup-source-link-market",
            "token_id": "token-yes",
            "volume_24h": 50000,
        }
        book = OrderBook(
            token_id="token-yes",
            bids=[BookLevel(price=0.49, size=500.0)],
            asks=[BookLevel(price=0.51, size=500.0)],
        )

        def _count_result() -> TweetCountResult:
            return TweetCountResult(
                tweets_so_far=54,
                hours_elapsed=24.0,
                hours_remaining=96.0,
                effective_elapsed=120.0,
                effective_remaining=0.0,
                rate_per_hour=1.0,
                expected_total=146.0,
                p_model=0.36,
                ci_low=80.0,
                ci_high=160.0,
                model_alpha=10.0,
                model_beta=10.0,
            )

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=book),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                side_effect=lambda **_: _count_result(),
            ),
        ):
            first = client.post("/api/count-signals", json=payload)
            second = client.post("/api/count-signals", json=payload)

        assert first.status_code == 200
        assert second.status_code == 200
        first_body = first.json()
        second_body = second.json()
        assert first_body["signal_recorded_at"] is not None
        assert second_body["signal_recorded_at"] == first_body["signal_recorded_at"]
        assert second_body["quote_snapshot_id"] is not None

        trade_resp = client.post(
            "/api/paper-trades",
            json={
                "market_id": payload["market_id"],
                "bracket": "50-60",
                "direction": second_body["direction"],
                "entry_price": second_body["p_market"],
                "size": 10.0,
                "p_model": second_body["p_model"],
                "p_final": second_body["p_final"],
                "p_market": second_body["p_market"],
                "kelly": second_body["kelly_fraction"],
                "signal_recorded_at": second_body["signal_recorded_at"],
                "quote_snapshot_id": second_body["quote_snapshot_id"],
                "manual_submitted_at": "2026-06-24T18:10:10Z",
                "manual_filled_at": "2026-06-24T18:10:20Z",
                "filled_size": 10.0,
                "actual_fill_price": second_body["p_market"],
                "fill_status": "filled",
            },
        )
        assert trade_resp.status_code == 200, trade_resp.json()
        trade_id = trade_resp.json()["id"]

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            history_rows = conn.execute(
                """
                SELECT recorded_at
                FROM signal_history
                WHERE market_id = ? AND bracket = '50-60'
                ORDER BY recorded_at
                """,
                [payload["market_id"]],
            ).fetchall()
            assert len(history_rows) == 1
            assert (
                count_signals._as_utc(history_rows[0][0]).isoformat()
                == first_body["signal_recorded_at"]
            )

            quote_row = conn.execute(
                """
                SELECT signal_recorded_at, status
                FROM signal_quote_snapshots
                WHERE id = ?
                """,
                [second_body["quote_snapshot_id"]],
            ).fetchone()
            assert quote_row is not None
            assert (
                count_signals._as_utc(quote_row[0]).isoformat()
                == second_body["signal_recorded_at"]
            )
            assert quote_row[1] == "ok"

            conn.execute(
                """
                UPDATE paper_trades
                SET status = 'resolved', resolved_yes = FALSE, pnl = 20.0
                WHERE id = ?
                """,
                [trade_id],
            )
            samples = load_samples_from_connection(conn)
        finally:
            db_dependency.close()

        assert len(samples) == 1
        assert samples[0].source_linked is True
        assert samples[0].has_bid_ask_quote is True
        assert samples[0].execution_complete is True

    def test_count_signal_logs_quote_snapshot_none_book_as_unavailable(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_quote_snapshot_none_book.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        count_signals._COUNT_CACHE.clear()
        client = TestClient(app)
        now = datetime.now(timezone.utc)

        payload = {
            "market_id": "quote-snapshot-none-book-market",
            "question": "Will Elon Musk post 50-60 tweets from May 30 to Jun 3, 2026?",
            "close_date": (now + timedelta(hours=96)).isoformat(),
            "start_date": (now - timedelta(hours=24)).isoformat(),
            "p_market": 0.50,
            "bankroll": 1000,
            "slug": "quote-snapshot-none-book-market",
            "token_id": "token-yes",
            "volume_24h": 50000,
        }

        with (
            patch("backend.routes.count_signals.fetch_tweet_count", return_value=54),
            patch("backend.routes.count_signals.fetch_book", return_value=None),
            patch(
                "backend.routes.count_signals.compute_bracket_probability",
                return_value=TweetCountResult(
                    tweets_so_far=54,
                    hours_elapsed=24.0,
                    hours_remaining=96.0,
                    effective_elapsed=120.0,
                    effective_remaining=0.0,
                    rate_per_hour=1.0,
                    expected_total=146.0,
                    p_model=0.65,
                    ci_low=80.0,
                    ci_high=160.0,
                    model_alpha=10.0,
                    model_beta=10.0,
                ),
            ),
        ):
            resp = client.post("/api/count-signals", json=payload)

        assert resp.status_code == 200

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            row = conn.execute(
                """
                SELECT status, missing_reason
                FROM signal_quote_snapshots
                WHERE market_id = ?
                """,
                ["quote-snapshot-none-book-market"],
            ).fetchone()
        finally:
            db_dependency.close()

        assert row is not None
        assert row[0] == "missing"
        assert row[1] == "book_unavailable"

    def test_count_signal_logs_history_timestamps_as_utc_wall_time(
        self,
        monkeypatch,
        tmp_path,
    ):
        previous_tz = _set_process_timezone("Europe/Riga")
        try:
            db_path = tmp_path / "signal_history_utc.duckdb"
            monkeypatch.setenv("DUCKDB_PATH", str(db_path))
            count_signals._COUNT_CACHE.clear()
            client = TestClient(app)
            now = datetime.now(timezone.utc)

            payload = {
                "market_id": "history-utc-market",
                "question": "Will Elon Musk post 10-20 tweets from June 1 to June 8, 2026?",
                "close_date": (now + timedelta(days=4)).isoformat(),
                "start_date": (now - timedelta(days=3)).isoformat(),
                "p_market": 0.5,
                "bankroll": 1000,
                "slug": "history-utc-market",
            }

            with patch("backend.routes.count_signals.fetch_tweet_count", return_value=10):
                resp = client.post("/api/count-signals", json=payload)

            assert resp.status_code == 200

            db_dependency = get_db()
            conn = next(db_dependency)
            try:
                ensure_signal_history_table(conn)
                row = conn.execute(
                    """
                    SELECT recorded_at, quote_recorded_at
                    FROM signal_history
                    WHERE market_id = ? AND bracket = ?
                    """,
                    ["history-utc-market", "10-20"],
                ).fetchone()
            finally:
                db_dependency.close()
        finally:
            _restore_process_timezone(previous_tz)

        assert row is not None
        recorded_at, quote_recorded_at = row
        assert recorded_at.tzinfo is not None
        recorded_at_utc = recorded_at.astimezone(timezone.utc)
        now_utc = datetime.now(timezone.utc)
        assert now_utc - timedelta(minutes=1) <= recorded_at_utc
        assert recorded_at_utc <= now_utc + timedelta(seconds=5)
        assert quote_recorded_at == recorded_at

    def test_count_signal_logs_history_with_dedup(
        self,
        monkeypatch,
        tmp_path,
    ):
        db_path = tmp_path / "signal_history.duckdb"
        monkeypatch.setenv("DUCKDB_PATH", str(db_path))
        client = TestClient(app)
        now = datetime.now(timezone.utc)

        payload = {
            "market_id": "history-market",
            "question": "Will Elon Musk post 10-20 tweets from June 1 to June 8, 2026?",
            "close_date": (now + timedelta(days=4)).isoformat(),
            "start_date": (now - timedelta(days=3)).isoformat(),
            "p_market": 0.5,
            "bankroll": 1000,
            "slug": "history-market",
        }

        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=10):
            first = client.post("/api/count-signals", json=payload)
            second = client.post("/api/count-signals", json=payload)

        assert first.status_code == 200
        assert second.status_code == 200

        history = client.get(
            "/api/signal-history",
            params={"market_id": "history-market", "bracket": "10-20"},
        )
        assert history.status_code == 200
        rows = history.json()
        assert len(rows) == 1
        assert rows[0]["p_model"] == pytest.approx(first.json()["p_model"])
        assert rows[0]["p_final"] == pytest.approx(first.json()["p_final"])
        assert rows[0]["p_market"] == pytest.approx(first.json()["p_market"])
        assert rows[0]["tweets_so_far"] == first.json()["tweets_so_far"]

        db_dependency = get_db()
        conn = next(db_dependency)
        try:
            ensure_signal_history_table(conn)
            conn.execute(
                """
                UPDATE signal_history
                SET recorded_at = CURRENT_TIMESTAMP - INTERVAL 6 MINUTE
                WHERE market_id = ?
                """,
                ["history-market"],
            )
            conn.commit()
        finally:
            db_dependency.close()

        with patch("backend.routes.count_signals.fetch_tweet_count", return_value=10):
            third = client.post("/api/count-signals", json=payload)
        assert third.status_code == 200

        updated_history = client.get(
            "/api/signal-history",
            params={"market_id": "history-market", "bracket": "10-20"},
        )
        assert updated_history.status_code == 200
        updated_rows = updated_history.json()
        assert len(updated_rows) == 2
        assert updated_rows[0]["recorded_at"] <= updated_rows[1]["recorded_at"]
