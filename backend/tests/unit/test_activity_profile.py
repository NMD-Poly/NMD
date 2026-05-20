"""Unit tests for activity_profile.py."""
import pytest
from datetime import datetime, timezone
from backend.engine.activity_profile import (
    HOURLY_PROFILE,
    effective_hours,
    activity_weight_now,
)


class TestProfile:
    def test_profile_length(self):
        assert len(HOURLY_PROFILE) == 24

    def test_profile_sum_equals_24(self):
        assert sum(HOURLY_PROFILE) == pytest.approx(24.0, rel=1e-3)

    def test_all_weights_positive(self):
        assert all(w > 0 for w in HOURLY_PROFILE)

    def test_sleep_hours_low(self):
        # UTC 8-12 = CDT 3am-7am (sleep) — should all be < 0.5
        for h in range(8, 13):
            assert HOURLY_PROFILE[h] < 0.5, f"Hour {h} should be low (sleep)"

    def test_peak_hours_high(self):
        # UTC 1-2 = CDT 8pm-9pm (peak) — should be > 1.2
        for h in [1, 2]:
            assert HOURLY_PROFILE[h] > 1.2, f"Hour {h} should be peak"


class TestEffectiveHours:
    def _dt(self, hour_utc: int, day: int = 7) -> datetime:
        return datetime(2026, 5, day, hour_utc, 0, 0, tzinfo=timezone.utc)

    def test_zero_when_equal(self):
        t = self._dt(12)
        assert effective_hours(t, t) == 0.0

    def test_zero_when_reversed(self):
        assert effective_hours(self._dt(12), self._dt(10)) == 0.0

    def test_one_raw_hour_peak_gives_more_effective(self):
        # UTC 1am = CDT 8pm (peak, weight > 1)
        start = self._dt(1)
        end   = datetime(2026, 5, 7, 2, 0, 0, tzinfo=timezone.utc)
        eff = effective_hours(start, end)
        assert eff > 1.0, "Peak hour should give >1 effective hour"

    def test_one_raw_hour_sleep_gives_less_effective(self):
        # UTC 9am = CDT 4am (sleep, weight << 1)
        start = self._dt(9)
        end   = datetime(2026, 5, 7, 10, 0, 0, tzinfo=timezone.utc)
        eff = effective_hours(start, end)
        assert eff < 0.2, "Sleep hour should give <0.2 effective hours"

    def test_flat_48h_sums_to_48(self):
        # Over a full 48h window the mean weight = 1 → eff ≈ raw
        start = self._dt(0, day=7)
        end   = self._dt(0, day=9)
        eff = effective_hours(start, end)
        assert eff == pytest.approx(48.0, rel=1e-2)

    def test_monotone_grows_with_window(self):
        start = self._dt(10)
        mid   = self._dt(16)
        end   = self._dt(22)
        assert effective_hours(start, end) > effective_hours(start, mid)

    def test_night_window_eff_less_than_raw(self):
        # 6h window centered on sleep: 05-11 UTC
        start = datetime(2026, 5, 8, 5, 0, 0, tzinfo=timezone.utc)
        end   = datetime(2026, 5, 8, 11, 0, 0, tzinfo=timezone.utc)
        eff = effective_hours(start, end)
        assert eff < 6.0, "Overnight window should have fewer effective hours than raw"

    def test_handles_naive_utc(self):
        start = datetime(2026, 5, 7, 12, 0, 0)  # naive
        end   = datetime(2026, 5, 7, 14, 0, 0)
        eff = effective_hours(start, end)
        assert eff > 0


class TestActivityWeightNow:
    def test_returns_float(self):
        assert isinstance(activity_weight_now(), float)

    def test_sleep_hour_low(self):
        sleep_time = datetime(2026, 5, 7, 9, 0, 0, tzinfo=timezone.utc)  # 4am CDT
        w = activity_weight_now(sleep_time)
        assert w < 0.2

    def test_peak_hour_high(self):
        peak_time = datetime(2026, 5, 7, 1, 0, 0, tzinfo=timezone.utc)  # 8pm CDT
        w = activity_weight_now(peak_time)
        assert w > 1.2
